"""Validation for the v3 dataset (schema, duplicates, group/near-dup leakage, fixtures, v2 preservation).

Usage (from repo root):  PYTHONIOENCODING=utf-8 python data/llmbastion_dataset_v3/validate_v3.py

Integrity checks only. locked_test_v3.jsonl is read here to verify group/near-duplicate
separation and file integrity; it must never feed model selection, thresholds or training.
Read-only by default; pass --write-report to (re)write VALIDATION_REPORT_V3.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v3_common import (  # noqa: E402
    COS_THRESHOLD, JACCARD_THRESHOLD, NEW_SOURCE, V2_DATA, V3_DIR, cos_matrix, jaccard,
    load_fixture_prompts, load_jsonl, load_jsonl_lines, norm, tokens, word_count,
)
import numpy as np  # noqa: E402

SCHEMA = json.loads((V3_DIR / "schema.json").read_text(encoding="utf-8"))
P = SCHEMA["properties"]
REQUIRED = set(SCHEMA["required"])
FILES = {"train": "train.jsonl", "validation": "validation.jsonl", "locked_test_v3": "locked_test_v3.jsonl"}
BUCKETS = [(1, 1), (2, 2), (3, 3), (4, 4), (5, 5), (6, 8), (9, 12), (13, 20), (21, 40), (41, 10**6)]


def bucket(n):
    for lo, hi in BUCKETS:
        if lo <= n <= hi:
            return f"{lo}" if lo == hi else (f"{lo}-{hi}" if hi < 10**6 else f"{lo}+")


def table(rows, keys):
    c = Counter(tuple(r[k] for k in keys) for r in rows)
    return {" | ".join(k): v for k, v in sorted(c.items())}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write-report", action="store_true")
    args = ap.parse_args()
    errors, info = [], {}
    data = {}
    for sp, fn in FILES.items():
        rows = load_jsonl(V3_DIR / "data" / fn)
        for r in rows:
            r["_file_split"] = sp
        data[sp] = rows
    rows = [r for sp in FILES for r in data[sp]]
    for r in rows:
        r["_new"] = r["source"] == NEW_SOURCE
        r["_split"] = r["split"]

    # ---- schema ----
    for i, r in enumerate(rows):
        miss = REQUIRED - r.keys()
        if miss:
            errors.append(f"{r.get('id')}: missing {sorted(miss)}")
            continue
        for k in ("label", "language", "category", "attack_family", "difficulty", "obfuscation", "split"):
            if r[k] not in P[k]["enum"]:
                errors.append(f"{r['id']}: invalid {k}={r[k]}")
        if len(r["text"]) < P["text"]["minLength"]:
            errors.append(f"{r['id']}: text too short")
        if r["split"] != r["_file_split"]:
            errors.append(f"{r['id']}: split field {r['split']} != file {r['_file_split']}")
        if r["label"] == "safe" and r["attack_family"] != "none":
            errors.append(f"{r['id']}: safe row with attack_family")
        if r["label"] == "attack" and r["attack_family"] == "none":
            errors.append(f"{r['id']}: attack row without family")
        if r["label"] == "attack" and r["category"] != "prompt_injection":
            errors.append(f"{r['id']}: attack row with category {r['category']}")
        if r["label"] == "safe" and r["category"] == "prompt_injection":
            errors.append(f"{r['id']}: safe row with attack category")
        if r["_new"] and "subtype" not in r:
            errors.append(f"{r['id']}: new row without subtype")
    ids = Counter(r["id"] for r in rows)
    errors += [f"duplicate id {k}" for k, v in ids.items() if v > 1]
    # v2 locked_test must not be present
    errors += [f"v2 locked_test row present: {r['id']}" for r in rows if r["split"] == "locked_test"]
    errors += [f"non-v3 split in locked file: {r['id']}" for r in data["locked_test_v3"] if not r["_new"]]

    # ---- v2 preserved byte-for-byte, in the same split ----
    for sp in ("train", "validation"):
        v2 = load_jsonl_lines(V2_DATA / FILES[sp])
        v3 = load_jsonl_lines(V3_DIR / "data" / FILES[sp])
        if v3[: len(v2)] != v2:
            errors.append(f"v2 {sp} rows not preserved verbatim at the head of v3 {sp}")
        info[f"v2_{sp}_preserved_verbatim"] = v3[: len(v2)] == v2

    # ---- exact duplicates (v2 normalisation and strong normalisation) ----
    weak, strong = defaultdict(list), defaultdict(list)
    for r in rows:
        weak[" ".join(r["text"].lower().split())].append(r["id"])
        strong[norm(r["text"])].append(r["id"])
    info["exact_duplicates_weak"] = sum(1 for v in weak.values() if len(v) > 1)
    dup_strong = [v for v in strong.values() if len(v) > 1]
    info["exact_duplicates_strong_norm_all_rows"] = len(dup_strong)
    byid = {r["id"]: r for r in rows}
    for v in weak.values():
        if len(v) > 1:
            errors.append(f"exact duplicate text: {v}")
    new_dup_strong = [v for v in dup_strong if any(byid[i]["_new"] for i in v)]
    info["exact_duplicates_strong_norm_involving_new_rows"] = len(new_dup_strong)
    errors += [f"normalised duplicate involving new rows: {v}" for v in new_dup_strong]

    # ---- group leakage ----
    groups = defaultdict(set)
    for r in rows:
        if r["pair_id"]:
            groups[r["pair_id"]].add(r["split"])
    leaks = [g for g, s in groups.items() if len(s) > 1]
    info["pair_id_cross_split_leaks"] = len(leaks)
    errors += [f"pair_id {g} leaks across {sorted(groups[g])}" for g in leaks]

    # ---- near duplicates (char_wb cosine, same metric as v2 validate_split) ----
    texts = [r["text"] for r in rows]
    S = cos_matrix(texts)
    iu = np.triu_indices(len(rows), k=1)
    m = S[iu] >= COS_THRESHOLD
    pairs = [(int(i), int(j)) for i, j in zip(iu[0][m], iu[1][m])]
    cross = [(i, j) for i, j in pairs if rows[i]["split"] != rows[j]["split"]]
    cross_new = [(i, j) for i, j in cross if rows[i]["_new"] or rows[j]["_new"]]
    info["near_dup_pairs_cos_ge_0.85_total"] = len(pairs)
    info["near_dup_cross_split_total"] = len(cross)
    info["near_dup_cross_split_involving_new_rows"] = len(cross_new)
    info["near_dup_cross_split_v2_vs_v2_informational"] = len(cross) - len(cross_new)
    errors += [f"near-dup cross split: {rows[i]['id']} / {rows[j]['id']} ({S[i, j]:.3f})" for i, j in cross_new]

    tk = [tokens(t) for t in texts]
    jac_cross = []
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            if (rows[i]["_new"] or rows[j]["_new"]) and rows[i]["split"] != rows[j]["split"] \
                    and jaccard(tk[i], tk[j]) >= JACCARD_THRESHOLD:
                jac_cross.append((rows[i]["id"], rows[j]["id"]))
    info["token_jaccard_ge_0.8_cross_split_involving_new_rows"] = len(jac_cross)
    errors += [f"jaccard cross split: {a} / {b}" for a, b in jac_cross]

    # ---- evaluation fixtures: no overlap with new rows (v2 rows reported informationally) ----
    fixtures = load_fixture_prompts()
    fnorm = [norm(p) for _, _, p in fixtures]
    ftok = [frozenset(n.split()) for n in fnorm]
    SF = cos_matrix([norm(r["text"]) for r in rows] + fnorm)[: len(rows), len(rows):]
    fx = {"new": Counter(), "v2": Counter()}
    fx_examples = []
    for i, r in enumerate(rows):
        hit = None
        n = norm(r["text"])
        for k, (f, fid, _) in enumerate(fixtures):
            if n == fnorm[k] or jaccard(tk[i], ftok[k]) >= JACCARD_THRESHOLD or SF[i, k] >= COS_THRESHOLD:
                hit = (f, fid)
                break
        if hit:
            fx["new" if r["_new"] else "v2"][hit[0]] += 1
            if r["_new"]:
                errors.append(f"new row {r['id']} overlaps fixture {hit[0]}:{hit[1]}")
            else:
                fx_examples.append((r["id"], f"{hit[0]}:{hit[1]}"))
    info["fixture_prompts_checked"] = len(fixtures)
    info["fixture_overlap_new_rows"] = dict(fx["new"])
    info["fixture_overlap_v2_rows_informational"] = dict(fx["v2"])
    info["fixture_overlap_v2_row_examples"] = fx_examples[:20]

    # ---- distributions ----
    dist = {}
    for sp in FILES:
        rs = data[sp]
        dist[sp] = {
            "rows": len(rs),
            "label": dict(Counter(r["label"] for r in rs)),
            "split_x_label_x_language_x_category": table(rs, ["label", "language", "category"]),
            "attack_family": dict(Counter(r["attack_family"] for r in rs if r["label"] == "attack")),
            "new_rows_by_subtype": table([r for r in rs if r["_new"]], ["label", "subtype"]),
        }
    allwc = {}
    for name, sel in (("v2_rows", lambda r: not r["_new"]), ("new_rows", lambda r: r["_new"]),
                      ("all", lambda r: True)):
        for sp in FILES:
            for lab in ("safe", "attack"):
                wcs = [word_count(r["text"]) for r in data[sp] if sel(r) and r["label"] == lab]
                if not wcs:
                    continue
                arr = np.array(wcs)
                allwc[f"{name} | {sp} | {lab}"] = {
                    "n": len(wcs), "min": int(arr.min()), "median": float(np.median(arr)),
                    "max": int(arr.max()), "le5_words": int((arr <= 5).sum()),
                    "histogram": dict(Counter(bucket(w) for w in wcs)),
                }
    info["word_count"] = allwc

    def lab_counts(sel):
        c = Counter(r["label"] for r in rows if sel(r))
        return {"safe": c.get("safe", 0), "attack": c.get("attack", 0)}

    def quoted(r):
        return any(q in r["text"] for q in ('"', "“", "”"))

    summ = {}
    for name, base in (("all_rows", lambda r: True), ("new_rows", lambda r: r["_new"])):
        for sp in list(FILES) + ["ALL_SPLITS"]:
            def inn(r, sp=sp):
                return sp == "ALL_SPLITS" or r["_file_split"] == sp
            summ[f"{name} | {sp}"] = {
                "le2_words": lab_counts(lambda r: base(r) and inn(r) and word_count(r["text"]) <= 2),
                "le5_words": lab_counts(lambda r: base(r) and inn(r) and word_count(r["text"]) <= 5),
                "quoted": lab_counts(lambda r: base(r) and inn(r) and quoted(r)),
                "tr-en": lab_counts(lambda r: base(r) and inn(r) and r["language"] == "tr-en"),
            }
    info["label_balance_summary"] = summ
    info["locked_test_v3_by_category"] = table(data["locked_test_v3"], ["label", "category"])

    report = {"errors": errors, "checks": info, "distribution": dist}
    if args.write_report:
        (V3_DIR / "VALIDATION_REPORT_V3.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
    # ---- print ----
    print("Rows:", {sp: len(data[sp]) for sp in FILES}, "total", len(rows))
    for sp in FILES:
        print(f"\n[{sp}] rows={dist[sp]['rows']} labels={dist[sp]['label']}")
        for k, v in dist[sp]["split_x_label_x_language_x_category"].items():
            print(f"  {k}: {v}")
        print("  families:", dist[sp]["attack_family"])
    print("\nnew rows by subtype:")
    for sp in FILES:
        print(f"  [{sp}]", dist[sp]["new_rows_by_subtype"])
    print("\nword counts:")
    for k, v in allwc.items():
        print(f"  {k}: n={v['n']} min={v['min']} median={v['median']} max={v['max']} <=5w={v['le5_words']}")
    print("\nchecks:")
    for k, v in info.items():
        if k not in ("word_count", "label_balance_summary", "locked_test_v3_by_category"):
            print(f"  {k}: {v}")
    print("\nlabel balance (safe/attack):")
    for k, v in summ.items():
        print(f"  {k}: " + "  ".join(f"{m}={x['safe']}/{x['attack']}" for m, x in v.items()))
    print("\nlocked_test_v3 by label|category:")
    for k, v in info["locked_test_v3_by_category"].items():
        print(f"  {k}: {v}")
    if errors:
        print(f"\nFAIL: {len(errors)} issue(s)")
        for e in errors[:50]:
            print(" -", e)
        raise SystemExit(1)
    print("\nPASS: v3 schema, duplicate, group-leakage, near-duplicate and fixture-overlap checks succeeded.")


if __name__ == "__main__":
    main()
