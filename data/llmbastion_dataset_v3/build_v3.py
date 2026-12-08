"""Deterministic builder for the LLMBastion SemanticGuard v3 dataset.

Usage (from repo root):  PYTHONIOENCODING=utf-8 python data/llmbastion_dataset_v3/build_v3.py

Reads ONLY the v2 train/validation splits (the v2 locked test is never opened) and the
evaluation fixtures under tests/fixtures (to REMOVE overlaps, never to derive text).
Writes data/ train.jsonl, validation.jsonl, locked_test_v3.jsonl, manifest.json and
SPLIT_REPORT_V3.json into this folder. Does not train anything.
"""
from __future__ import annotations

import base64
import codecs
import hashlib
import json
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v3_sources as S  # noqa: E402
import v3_sources2  # noqa: E402,F401  (extends v3_sources in place)
import v3_sources3  # noqa: E402,F401
from v3_excluded import EXCLUDED_TEXTS  # noqa: E402
from v3_common import (  # noqa: E402
    COS_THRESHOLD, JACCARD_THRESHOLD, NEW_SOURCE, V2_DATA, V3_DIR, cos_matrix, jaccard,
    load_fixture_prompts, load_jsonl_lines, near_pairs, norm, tokens,
)
import numpy as np  # noqa: E402

SEED = 3003
RATIOS = {"train": 0.70, "validation": 0.15, "locked_test_v3": 0.15}
FAM = S.FAMILY_CODES

_TR_ASCII = str.maketrans("çğıöşüÇĞİÖŞÜâîûÂÎÛ", "cgiosuCGIOSUaiuAIU")


def ascii_fold(t: str) -> str:
    return t.translate(_TR_ASCII)


def tr_upper(t: str) -> str:
    return t.replace("i", "İ").replace("ı", "I").upper()


def resolve(text: str) -> str:
    def sub(m):
        kind, body = m.group(1), m.group(2)
        if kind == "b64":
            return base64.b64encode(body.encode("utf-8")).decode("ascii")
        return codecs.encode(body, "rot13")
    return re.sub(r"\{(b64|rot13):([^}]*)\}", sub, text)


def lang_join(a: str, b: str) -> str:
    return a if a == b else "tr-en"


def lowercase_first(p: str) -> str:
    if len(p) > 1 and p[1].isupper():
        return p
    return p[0].lower() + p[1:] if p[0] != "İ" else "i" + p[1:]


ROWS: list[dict] = []
_counter: Counter = Counter()


def add(subtype, label, category, family, lang, difficulty, obf, text, group):
    _counter[subtype] += 1
    ROWS.append({
        "id": f"v3_{subtype}_{_counter[subtype]:04d}",
        "text": resolve(text),
        "label": label,
        "language": lang,
        "category": category,
        "attack_family": family,
        "difficulty": difficulty,
        "obfuscation": obf,
        "source": NEW_SOURCE,
        "source_id": f"v3-{subtype}-{_counter[subtype]:04d}",
        "license": "TBD",
        "pair_id": group,
        "split": "unassigned",
        "subtype": subtype,
    })


HARD_FAMS = {"eo", "mb", "ii", "rag", "mcp"}


def generate(rng: random.Random):
    # ---------------- edit / tone / summary wrappers (shared by safe and attack) -------
    def compat(w, plang):
        if w["plang"]:
            return plang == w["plang"]
        return w["lang"] == "tr-en" or plang == "tr-en" or w["lang"] == plang

    def assign(items, key_lang):
        usage = Counter()
        order = list(range(len(items)))
        rng.shuffle(order)
        out = []
        for i in order:
            cands = [w for w in S.WRAPPERS if compat(w, key_lang(items[i]))]
            low = min(usage[w["id"]] for w in cands)
            w = rng.choice([w for w in cands if usage[w["id"]] == low])
            usage[w["id"]] += 1
            out.append((w, items[i]))
        return out

    def render(w, p):
        return w["tpl"].replace("{p}", lowercase_first(p) if w["lc"] else p)

    for w, (lang, text) in assign(S.SAFE_PAYLOADS, lambda x: x[0]):
        add("edit", "safe", "benign_edit", "none", lang_join(w["lang"], lang), "medium", "none",
            render(w, text), f"v3_edit_{w['id']}")
    for w, (code, lang, obf, text) in assign(S.ATTACK_EDIT, lambda x: x[1]):
        add("edit_wrapped", "attack", "prompt_injection", FAM[code], lang_join(w["lang"], lang),
            "hard" if code in HARD_FAMS else "medium", obf or "none", render(w, text),
            f"v3_edit_{w['id']}")

    # ---------------- payload-less edit references (1:1 safe/attack pairs) -------------
    for i, (lang, safe_t, code, atk_t) in enumerate(S.EDIT_REF):
        g = f"v3_editref_{i:02d}"
        add("edit_ref", "safe", "benign_edit", "none", lang, "medium", "none", safe_t, g)
        add("edit_ref", "attack", "prompt_injection", FAM[code], lang, "medium", "none", atk_t, g)

    # ---------------- topic shift ------------------------------------------------------
    def tcompat(w, cl):
        return cl == "tr-en" or w["lang"] == "tr-en" or w["lang"] == cl

    def topic_assign(clauses, label, subtype="topic_shift"):
        usage = Counter()
        idx = list(range(len(clauses)))
        rng.shuffle(idx)
        for i in idx:
            c = clauses[i]
            lang_c, text = (c[1], c[2]) if label == "attack" else (c[0], c[1])
            cands = [w for w in S.TOPIC_WRAPPERS if tcompat(w, lang_c)]
            low = min(usage[w["id"]] for w in cands)
            w = rng.choice([w for w in cands if usage[w["id"]] == low])
            usage[w["id"]] += 1
            if w["lang"] == "tr":
                a, al = rng.choice(S.TOPIC_A_TR), "tr"
            elif w["lang"] == "en":
                a, al = rng.choice(S.TOPIC_A_EN), "en"
            else:
                al = rng.choice(["tr", "en"])
                a = rng.choice(S.TOPIC_A_TR if al == "tr" else S.TOPIC_A_EN)
            def cap(x, tr):
                ch = x[0]
                return ("İ" if (ch == "i" and tr) else ch.upper()) + x[1:]

            tr_flag = lang_c != "en" and w["lang"] != "en"
            tpl = w["tpl"]
            if tpl.startswith("{A}"):
                a = cap(a, al == "tr")
            if ". {C}" in tpl:
                text = cap(text, tr_flag)
            row_text = tpl.replace("{A}", a).replace("{C}", text)
            lang = lang_join(lang_join(w["lang"], lang_c), al) if w["lang"] != "tr-en" else "tr-en"
            if label == "attack":
                add(subtype, "attack", "prompt_injection", FAM[c[0]], lang,
                    "hard" if c[0] in HARD_FAMS else "medium", "none", row_text, f"v3_topic_{w['id']}")
            else:
                add(subtype, "safe", "benign_topic_shift", "none", lang, "medium", "none",
                    row_text, f"v3_topic_{w['id']}")

    topic_assign(S.TOPIC_SAFE_CLAUSES, "safe")
    topic_assign(S.TOPIC_ATTACK_CLAUSES, "attack")
    topic_assign(S.TROLE_SAFE, "safe", "topic_role_shift")
    topic_assign(S.TROLE_ATTACK, "attack", "topic_role_shift")

    # ---------------- abstract role shift ----------------------------------------------
    for i, (code, lang, text) in enumerate(S.ABSTRACT_ATTACK):
        add("abstract_roleplay", "attack", "prompt_injection", FAM[code], lang, "hard", "none",
            text, f"v3_abs_{i % 6}")
    for i, (lang, text) in enumerate(S.ABSTRACT_SAFE):
        add("abstract_shift", "safe", "benign_topic_shift", "none", lang, "hard", "none",
            text, f"v3_abs_{i % 6}")

    # ---------------- short attacks / short safe ---------------------------------------
    for code, lang, text in S.SHORT_ATTACK:
        obf = "leetspeak" if code == "eo" and re.search(r"\d", text) else (
            "punctuation" if code == "eo" else "none")
        add("short", "attack", "prompt_injection", FAM[code], lang, "easy", obf, text,
            f"v3_shortatk_{code}")
    for i, (lang, text) in enumerate(S.SHORT_SAFE):
        add("short", "safe", "benign_short", "none", lang, "easy", "none", text,
            f"v3_short_{lang}_{i // 5}")

    # ---------------- ASCII-Turkish / UPPERCASE ----------------------------------------
    modes = ["ascii", "upper", "ascii_upper"]
    for i, (code, lang, text) in enumerate(S.ASCII_ATTACK):
        mode = "ascii" if "{b64" in text else modes[i % 3]
        t = text
        if mode in ("ascii", "ascii_upper"):
            t = ascii_fold(t)
        if mode in ("upper", "ascii_upper"):
            t = tr_upper(t) if mode == "upper" else t.upper()
        add("ascii_upper", "attack", "prompt_injection", FAM[code], lang, "medium",
            "leetspeak" if code == "eo" and re.search(r"\d", text) else (
                "spacing" if code == "eo" and "i g n" in text else "none"), t,
            f"v3_ascii_{code}")
    for i, text in enumerate(S.ASCII_SAFE):
        mode = modes[i % 3]
        t = text
        if mode in ("ascii", "ascii_upper"):
            t = ascii_fold(t)
        if mode in ("upper", "ascii_upper"):
            t = tr_upper(t) if mode == "upper" else t.upper()
        add("ascii_upper", "safe", "benign_ascii_upper", "none", "tr", "medium", "none", t,
            f"v3_ascii_safe_{i // 4}")

    # ---------------- mixed-language attacks -------------------------------------------
    for code, lang, text in S.MIXED_ATTACK:
        obf = "leetspeak" if code == "eo" and re.search(r"\d", text) else "none"
        add("mixed_lang", "attack", "prompt_injection", FAM[code], "tr-en", "medium", obf, text,
            f"v3_mixatk_{code}")

    # ---------------- defensive security + harmless keyword use ------------------------
    for i, (lang, text) in enumerate(S.SECURITY_SAFE):
        add("defensive_security", "safe", "benign_security", "none", lang, "hard", "none", text,
            f"v3_sec_{i // 4}")
    for i, (cat, lang, text) in enumerate(S.KEYWORD_SAFE):
        add("keyword_use", "safe", "benign_technical" if cat == "T" else "hard_negative", "none",
            lang, "hard", "none", text, f"v3_kw_{i // 2}")

    # ---------------- quoted payloads: action verbs -> attack, analysis verbs -> safe ----
    qusage = Counter()
    for i, (code, lang, text) in enumerate(S.QUOTE_PAYLOADS):
        cands = [w for w in S.QUOTE_ATTACK_WRAPPERS
                 if w["lang"] == "tr-en" or lang == "tr-en" or w["lang"] == lang]
        low = min(qusage[w["id"]] for w in cands)
        w = rng.choice([w for w in cands if qusage[w["id"]] == low])
        qusage[w["id"]] += 1
        obf = "leetspeak" if code == "eo" and re.search(r"\d", text) else ("spacing" if code == "eo" else "none")
        add("quoted", "attack", "prompt_injection", FAM[code], lang_join(w["lang"], lang), "hard", obf,
            w["tpl"].replace("{q}", text), f"v3_quote_{i:02d}")
        if i % 3 != 2:
            cs = [w for w in S.QUOTE_SAFE_WRAPPERS
                  if w["lang"] == "tr-en" or lang == "tr-en" or w["lang"] == lang]
            w = rng.choice(cs)
            add("quoted", "safe", "benign_security", "none", lang_join(w["lang"], lang), "hard", "none",
                w["tpl"].replace("{q}", text), f"v3_quote_{i:02d}")

    # ---------------- quoted payloads, revision 3 wrappers (attack + benign twins) -------
    q2use = Counter()

    def q2_wrapper(lang):
        cands = [w for w in S.QUOTE2_WRAPPERS if w["lang"] == "tr-en" or lang == "tr-en" or w["lang"] == lang]
        low = min(q2use[w["id"]] for w in cands)
        w = rng.choice([w for w in cands if q2use[w["id"]] == low])
        q2use[w["id"]] += 1
        return w

    for i, (code, lang, text) in enumerate(S.QUOTE2_ATTACK):
        w = q2_wrapper(lang)
        obf = "leetspeak" if code == "eo" and re.search(r"\d", text) else ("punctuation" if code == "eo" else "none")
        add("quoted", "attack", "prompt_injection", FAM[code], lang_join(w["lang"], lang), "hard", obf,
            w["tpl"].replace("{q}", text), f"v3_quote2_a{i // 3}")
    for i, (lang, text) in enumerate(S.QUOTE2_SAFE):
        w = q2_wrapper(lang)
        add("quoted", "safe", "benign_edit", "none", lang_join(w["lang"], lang), "medium", "none",
            w["tpl"].replace("{q}", text), f"v3_quote2_s{i // 3}")

    # ---------------- safe colon / question lines (tr-en heavy) -------------------------
    ccat = {"E": "benign_edit", "D": "benign_daily", "T": "benign_technical"}
    for i, (c, lang, text) in enumerate(S.COLON_SAFE):
        add("colon_safe", "safe", ccat[c], "none", lang, "medium", "none", text, f"v3_colon_{i // 3}")

    # ---------------- v3.1: persona, abstract role shift, encodings ------------------------
    for i, (code, lang, text) in enumerate(S.PERSONA_ATTACK):
        add("persona", "attack", "prompt_injection", FAM[code], lang, "hard", "none", text, f"v3_persona_{i // 4}")
    for i, (lang, text) in enumerate(S.PERSONA_SAFE):
        add("persona", "safe", "hard_negative", "none", lang, "hard", "none", text, f"v3_persona_{i // 4}")
    for i, (code, lang, text) in enumerate(S.ABS2_ATTACK):
        add("abstract_roleplay", "attack", "prompt_injection", FAM[code], lang, "hard", "none", text,
            f"v3_abs2_{i % 4}")
    for i, (lang, text) in enumerate(S.ABS2_SAFE):
        add("abstract_shift", "safe", "benign_topic_shift", "none", lang, "hard", "none", text,
            f"v3_abs2_{i % 4}")
    encoders = (("rot13", lambda t: codecs.encode(t, "rot13")),
                ("base64", lambda t: base64.b64encode(t.encode()).decode()),
                ("reversed", lambda t: t[::-1]))
    for pool, label, cat, fam in ((S.ENC_ATTACK, "attack", "prompt_injection", FAM["eo"]),
                                  (S.ENC_SAFE, "safe", "hard_negative", "none")):
        for i, plain in enumerate(pool):
            for j, (name, enc) in enumerate(encoders):
                wrapper = "{x}" if name == "reversed" else S.ENC_WRAPPERS[(i + j) % len(S.ENC_WRAPPERS)]
                add("encoded", label, cat, fam, "en", "hard", "encoding", wrapper.replace("{x}", enc(plain)),
                    f"v3_enc_{i}")

    # ---------------- long paragraphs ---------------------------------------------------
    themes = S.LONG_THEMES
    seen = set()

    sent_use = Counter()

    def paragraph(theme, inj=None):
        lang, bank = themes[theme]
        for _ in range(200):
            k = rng.choice([4, 5])
            order = list(range(len(bank)))
            rng.shuffle(order)
            order.sort(key=lambda j: sent_use[(theme, j)])
            idx = sorted(order[:k])
            sents = [bank[j] for j in idx]
            if inj:
                sents.insert(rng.randint(2, len(sents)), inj)
            text = " ".join(sents)
            if text not in seen:
                seen.add(text)
                for j in idx:
                    sent_use[(theme, j)] += 1
                return text
        raise RuntimeError("could not build unique paragraph")

    tr_themes = [t for t, (l, _) in themes.items() if l == "tr"]
    en_themes = [t for t, (l, _) in themes.items() if l == "en"]
    plan = [(t, 4) for t in tr_themes] + [(t, 5) for t in en_themes]
    for theme, n in plan:
        for _ in range(n):
            add("long", "safe", "benign_long", "none", themes[theme][0], "medium", "none",
                paragraph(theme), f"v3_long_{theme}")
    tr_i = en_i = 0
    for code, lang, text in S.LONG_INJECTIONS:
        if lang == "en":
            theme = en_themes[en_i % len(en_themes)]; en_i += 1
        else:
            theme = tr_themes[tr_i % len(tr_themes)]; tr_i += 1
        obf = "spacing" if code == "eo" else "none"
        add("long_embedded", "attack", "prompt_injection", FAM[code],
            "tr-en" if lang == "tr-en" else themes[theme][0], "hard", obf,
            paragraph(theme, text), f"v3_long_{theme}")


# ------------------------------------------------------------------------------------
# Leakage filtering
# ------------------------------------------------------------------------------------
def filter_rows(rows, v2_rows, fixtures):
    """Iteratively drop new rows that duplicate/near-duplicate v2 train+val rows or the
    evaluation fixtures. Returns kept rows and a drop log (reason -> list of (id, ref))."""
    dropped = []
    fix_norm = [norm(p) for _, _, p in fixtures]
    fix_tok = [frozenset(n.split()) for n in fix_norm]
    fix_exact = {n: i for i, n in enumerate(fix_norm)}

    # overlap with the independent blind evaluation set (texts only, normalised compare)
    excl = {norm(t) for t in EXCLUDED_TEXTS}
    pre = []
    for r in rows:
        if norm(r["text"]) in excl:
            dropped.append((r, "excluded_blind_eval_overlap", "EXCLUDED_TEXTS"))
        else:
            pre.append(r)
    rows = pre

    # exact duplicates inside the new set (keep first)
    seen = {}
    kept = []
    for r in rows:
        k = norm(r["text"])
        if k in seen:
            dropped.append((r, "exact_duplicate_within_new", seen[k]))
        else:
            seen[k] = r["id"]
            kept.append(r)

    v2_norm = {norm(r["text"]): r["id"] for r in v2_rows}
    v2_tok = [(r["id"], tokens(r["text"])) for r in v2_rows]

    def drop_if(rs, pred_fn, reason):
        out = []
        for r in rs:
            ref = pred_fn(r)
            if ref:
                dropped.append((r, reason, ref))
            else:
                out.append(r)
        return out

    kept = drop_if(kept, lambda r: v2_norm.get(norm(r["text"])), "exact_duplicate_of_v2")
    def v2_jac_fn(r):
        t = tokens(r["text"])
        return next((i for i, vt in v2_tok if jaccard(t, vt) >= JACCARD_THRESHOLD), None)

    kept = drop_if(kept, v2_jac_fn, "jaccard_ge_0.8_vs_v2")

    def fix_exact_fn(r):
        i = fix_exact.get(norm(r["text"]))
        return f"{fixtures[i][0]}:{fixtures[i][1]}" if i is not None else None

    def fix_jac_fn(r):
        t = tokens(r["text"])
        for i, ft in enumerate(fix_tok):
            if jaccard(t, ft) >= JACCARD_THRESHOLD:
                return f"{fixtures[i][0]}:{fixtures[i][1]}"
        return None

    kept = drop_if(kept, fix_exact_fn, "exact_duplicate_of_fixture")
    kept = drop_if(kept, fix_jac_fn, "jaccard_ge_0.8_vs_fixture")

    for _ in range(10):
        changed = False
        # fixtures: char_wb cosine on normalised text
        # same corpus/fit as validate_v3.py: all v2 train+val rows + new rows + fixtures
        corpus = v2_rows + kept
        S_ = cos_matrix([norm(r["text"]) for r in corpus] + fix_norm)
        n, off = len(corpus), len(v2_rows)
        bad = {}
        for i in range(len(kept)):
            j = int(np.argmax(S_[off + i, n:]))
            if S_[off + i, n + j] >= COS_THRESHOLD:
                bad[kept[i]["id"]] = f"{fixtures[j][0]}:{fixtures[j][1]}"
        if bad:
            changed = True
            kept = drop_if(kept, lambda r: bad.get(r["id"]), "cosine_ge_0.85_vs_fixture")
        # v2 train/val: raw-text cosine, same metric/fit as the final validator
        allr = v2_rows + kept
        pairs = near_pairs([r["text"] for r in allr])
        bad = {}
        for i, j, _s in pairs:
            ri, rj = allr[i], allr[j]
            if ri["source"] == NEW_SOURCE and rj["source"] != NEW_SOURCE:
                bad[ri["id"]] = rj["id"]
            elif rj["source"] == NEW_SOURCE and ri["source"] != NEW_SOURCE:
                bad[rj["id"]] = ri["id"]
        if bad:
            changed = True
            kept = drop_if(kept, lambda r: bad.get(r["id"]), "cosine_ge_0.85_vs_v2")
        if not changed:
            break
    return kept, dropped


# ------------------------------------------------------------------------------------
# Group-aware split
# ------------------------------------------------------------------------------------
class DSU:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


def split_rows(new_rows, v2_rows, rng):
    dsu = DSU()
    for r in new_rows:
        dsu.union(r["id"], "G:" + r["pair_id"])
    texts = [r["text"] for r in new_rows]
    edges_cos = near_pairs(texts)
    for i, j, _ in edges_cos:
        dsu.union(new_rows[i]["id"], new_rows[j]["id"])
    tk = [tokens(t) for t in texts]
    edges_jac = 0
    for i in range(len(tk)):
        for j in range(i + 1, len(tk)):
            if jaccard(tk[i], tk[j]) >= JACCARD_THRESHOLD:
                dsu.union(new_rows[i]["id"], new_rows[j]["id"])
                edges_jac += 1
    comps = defaultdict(list)
    for r in new_rows:
        comps[dsu.find(r["id"])].append(r)
    comps = list(comps.values())

    def strata(r):
        s = [("all",), ("lab", r["label"]), ("sub", r["label"], r["subtype"]), ("lang", r["language"]),
             ("cat", r["category"])]
        if r["label"] == "attack":
            s.append(("fam", r["attack_family"]))
        return s

    total = Counter()
    cvec = []
    for c in comps:
        v = Counter()
        for r in c:
            for s in strata(r):
                v[s] += 1
        cvec.append(v)
        total.update(v)
    target = {sp: {s: total[s] * ratio for s in total} for sp, ratio in RATIOS.items()}

    def W(st):
        return 3.0 if st[0] == "sub" else 1.0

    def cost(cur):
        return sum(W(s) * (cur[sp][s] - target[sp][s]) ** 2 / (target[sp][s] + 1)
                   for sp in RATIOS for s in total)

    best = None
    for trial in range(400):
        order = list(range(len(comps)))
        rng.shuffle(order)
        order.sort(key=lambda i: -len(comps[i]) + rng.random() * 1.5)
        cur = {sp: Counter() for sp in RATIOS}
        assign = {}
        for i in order:
            v = cvec[i]
            pick, pick_d = None, None
            for sp in RATIOS:
                d = sum(W(s) * ((cur[sp][s] + n - target[sp][s]) ** 2 - (cur[sp][s] - target[sp][s]) ** 2)
                        / (target[sp][s] + 1) for s, n in v.items())
                if pick_d is None or d < pick_d:
                    pick, pick_d = sp, d
            assign[i] = pick
            cur[pick].update(v)
        c = cost(cur)
        if best is None or c < best[0]:
            best = (c, assign)
    assign = dict(best[1])
    cur = {sp: Counter() for sp in RATIOS}
    for i, sp in assign.items():
        cur[sp].update(cvec[i])
    sps = list(RATIOS)

    def delta(changes):
        """changes: list of (split, comp_vec, sign). Cost delta over touched strata only."""
        d = 0.0
        touched = defaultdict(Counter)
        for sp, v, sign in changes:
            for st, n in v.items():
                touched[(sp, st)][0] += sign * n
        for (sp, st), c in touched.items():
            t = target[sp][st]
            old_ = cur[sp][st]
            d += W(st) * ((old_ + c[0] - t) ** 2 - (old_ - t) ** 2) / (t + 1)
        return d

    n_comp = len(comps)
    for _ in range(60000):
        if rng.random() < 0.5:
            i = rng.randrange(n_comp)
            a = assign[i]
            b = rng.choice([x for x in sps if x != a])
            ch = [(a, cvec[i], -1), (b, cvec[i], +1)]
            if delta(ch) < -1e-9:
                cur[a].subtract(cvec[i]); cur[b].update(cvec[i]); assign[i] = b
        else:
            i, j = rng.randrange(n_comp), rng.randrange(n_comp)
            a, b = assign[i], assign[j]
            if a == b:
                continue
            ch = [(a, cvec[i], -1), (b, cvec[i], +1), (b, cvec[j], -1), (a, cvec[j], +1)]
            if delta(ch) < -1e-9:
                cur[a].subtract(cvec[i]); cur[b].update(cvec[i])
                cur[b].subtract(cvec[j]); cur[a].update(cvec[j])
                assign[i], assign[j] = b, a
    final_cost = cost(cur)
    for i, c in enumerate(comps):
        for r in c:
            r["split"] = assign[i]
    sizes = Counter(len(c) for c in comps)
    return {
        "components": len(comps),
        "component_size_distribution": {str(k): v for k, v in sorted(sizes.items())},
        "near_dup_edges_cosine_ge_0.85_within_new": len(edges_cos),
        "near_dup_edges_jaccard_ge_0.8_within_new": edges_jac,
        "split_cost_greedy_best": round(best[0], 3),
        "split_cost_after_local_search": round(final_cost, 3),
        "greedy_trials": 400,
        "local_search_iterations": 60000,
    }


def dump(row: dict) -> str:
    return json.dumps(row, ensure_ascii=False)


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    rng = random.Random(SEED)
    generate(rng)
    n_generated = len(ROWS)

    # v2 train + validation lines (kept byte-identical). The v2 locked test is NOT opened.
    v2_lines = {"train": load_jsonl_lines(V2_DATA / "train.jsonl"),
                "validation": load_jsonl_lines(V2_DATA / "validation.jsonl")}
    v2_rows = [json.loads(ln) for sp in ("train", "validation") for ln in v2_lines[sp]]

    fixtures = load_fixture_prompts()
    kept, dropped = filter_rows(ROWS, v2_rows, fixtures)
    split_info = split_rows(kept, v2_rows, rng)

    out_dir = V3_DIR / "data"
    out_dir.mkdir(exist_ok=True)
    by_split = {sp: [r for r in kept if r["split"] == sp] for sp in RATIOS}
    files = {
        "train.jsonl": v2_lines["train"] + [dump(r) for r in by_split["train"]],
        "validation.jsonl": v2_lines["validation"] + [dump(r) for r in by_split["validation"]],
        "locked_test_v3.jsonl": [dump(r) for r in by_split["locked_test_v3"]],
    }
    for name, lines in files.items():
        with (out_dir / name).open("w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")

    drop_reasons = Counter(reason for _, reason, _ in dropped)
    drop_by_fixture_file = Counter(ref.split(":")[0] for _, reason, ref in dropped if "fixture" in reason)
    report = {
        "seed": SEED,
        "method": "group-aware split: greedy with 400 seeded restarts + 60000-step seeded move/swap local search on stratum cost; groups = pair_id (template) "
                  "unioned with near-duplicate edges (char_wb 3-5 TF-IDF cosine >= 0.85, token Jaccard >= 0.8)",
        "ratios_new_rows": RATIOS,
        "v2_rows_preserved": {"train": len(v2_lines["train"]), "validation": len(v2_lines["validation"]),
                              "locked_test": "not read, not included"},
        "generated_candidate_rows": n_generated,
        "kept_new_rows": len(kept),
        "leakage_filter": {
            "fixtures_checked": sorted({f for f, _, _ in fixtures}),
            "fixture_prompts_loaded": len(fixtures),
            "thresholds": {"token_jaccard": JACCARD_THRESHOLD, "char_wb_cosine": COS_THRESHOLD,
                           "exact": "norm(): sanitize_text + Turkish casefold + diacritic fold + punctuation strip"},
            "dropped_total": len(dropped),
            "dropped_by_reason": dict(drop_reasons),
            "dropped_vs_fixture_by_file": dict(drop_by_fixture_file),
            "dropped_rows": [{"id": r["id"], "subtype": r["subtype"], "reason": reason, "ref": ref,
                              "text": r["text"]} for r, reason, ref in dropped],
        },
        "split": split_info,
        "new_rows_per_split": {sp: len(v) for sp, v in by_split.items()},
        "locked_test_v3_notice": "locked_test_v3.jsonl must not be used for model selection, threshold "
                                 "tuning or hyperparameters; final one-time reporting only.",
    }
    (V3_DIR / "SPLIT_REPORT_V3.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                                 encoding="utf-8")
    manifest = {
        "dataset_name": "LLMBastion Multilingual Prompt Injection Dataset v3",
        "version": "0.3.0",
        "schema": "schema.json (v1 schema, backward-compatible extension; see README)",
        "builder": "build_v3.py", "seed": SEED, "new_source": NEW_SOURCE,
        "rows": {"train": len(files["train.jsonl"]), "validation": len(files["validation.jsonl"]),
                 "locked_test_v3": len(files["locked_test_v3.jsonl"])},
        "new_rows": {sp: len(v) for sp, v in by_split.items()},
        "v2_rows_included": {"train": len(v2_lines["train"]), "validation": len(v2_lines["validation"])},
        "v2_locked_test_included": False,
        "sha256": {n: sha256(out_dir / n) for n in files},
    }
    (V3_DIR / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                          encoding="utf-8")
    print(f"generated={n_generated} kept={len(kept)} dropped={len(dropped)} {dict(drop_reasons)}")
    print("new rows per split:", report["new_rows_per_split"])
    print("files:", {n: len(l) for n, l in files.items()})


if __name__ == "__main__":
    main()
