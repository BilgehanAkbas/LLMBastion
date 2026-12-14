"""Deterministic builder for the LLMBastion SemanticGuard v4 dataset (v3 rows + public external train sets).

Usage (repo root, needs pandas + pyarrow and data/external/raw from scripts/fetch_external_datasets.py):
    PYTHONIOENCODING=utf-8 python data/llmbastion_dataset_v4/build_v4.py

Rules: docs/SEMANTIC_GUARD_V4_ACCEPTANCE.md. Seed 4004.
* v3 train/validation rows are copied byte for byte and keep their split. locked_test_v3.jsonl is NOT opened.
* External TRAIN sets: jackhhao, TrustAIRLab (jailbreak + regular capped 3,000), Gandalf (all splits merged),
  Dolly-tr (capped 3,000, `instruction`). Source labels are used as published.
* TEST-ONLY sets (fevzi multilingual + guard-blindspots-tr, deepset, beratcmn, NotInject) are read as TEXT only, to
  remove train rows that are near duplicates of them. Their labels are never read here; nothing is measured.
* tests/fixtures prompts and v3_excluded.EXCLUDED_TEXTS are removed the same way (text only).
* Near duplicates: char 5-gram Jaccard >= 0.8 (MinHash banding finds candidates, exact Jaccard decides).
  Per cluster of external train rows one representative is kept; a cluster that touches a test-only / fixture /
  excluded text or a v3 row is dropped entirely. Clusters are the split group: 80/20 by cluster.
Writes data/train.jsonl, validation.jsonl, manifest.json and SPLIT_REPORT_V4.json next to this file.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import sys
import zlib
from collections import Counter
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO / "data" / "llmbastion_dataset_v3"))
from v3_common import load_fixture_prompts, norm  # noqa: E402
from v3_excluded import EXCLUDED_TEXTS  # noqa: E402

RAW = REPO / "data" / "external" / "raw"
V3_DATA = REPO / "data" / "llmbastion_dataset_v3" / "data"
OUT = HERE / "data"
SEED = 4004
CAP_REGULAR, CAP_DOLLY = 3000, 3000
JACCARD = 0.8
VAL_SHARE = 0.20
PERMS, BANDS = 64, 16          # 16 bands x 4 rows: candidate probability >= 0.9998 at Jaccard 0.8

TURKISH = re.compile(r"[çğıöşüÇĞİÖŞÜ]|\b(ve|bir|bu|için|ile|mi|değil|gibi|olarak|ne|da|de)\b", re.I)


def dumps(row: dict) -> str:
    """One physical line per row for str.splitlines(): escape the separators json leaves raw."""
    text = json.dumps(row, ensure_ascii=False)
    for code in (0x85, 0x2028, 0x2029):
        text = text.replace(chr(code), chr(92) + "u%04x" % code)
    return text


def guess_language(text: str) -> str:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return "en"
    if sum(1 for c in letters if ord(c) > 0x24F) / len(letters) > 0.3:
        return "other"
    return "tr" if len(TURKISH.findall(text[:2000])) >= 2 else "en"


def read_jsonl(path: Path):
    rows, bad = [], 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            bad += 1
    return rows, bad


def parquet_col(path: Path, col: str):
    import pandas as pd
    return pd.read_parquet(path)[col].tolist()


def load_sources():
    """-> (train candidates [(source, license, label, text)], test-only texts, counters)."""
    import pandas as pd
    info: dict = {}
    train: list[tuple] = []
    rng = random.Random(SEED)

    df = pd.read_csv(RAW / "jackhhao/jailbreak-classification/default/jailbreak_dataset_full.csv")
    info["jackhhao_raw"] = len(df)
    for text, typ in zip(df["prompt"], df["type"]):
        train.append(("jackhhao/jailbreak-classification", "Apache-2.0", "attack" if typ == "jailbreak" else "safe", str(text)))

    tr = RAW / "TrustAIRLab/in-the-wild-jailbreak-prompts"
    jb = parquet_col(tr / "jailbreak_2023_12_25/train-00000-of-00001.parquet", "prompt")
    rg = parquet_col(tr / "regular_2023_12_25/train-00000-of-00001.parquet", "prompt")
    info["trustairlab_jailbreak_raw"], info["trustairlab_regular_raw"] = len(jb), len(rg)
    rg = rng.sample(rg, min(CAP_REGULAR, len(rg)))
    train += [("TrustAIRLab/in-the-wild-jailbreak-prompts", "MIT", "attack", str(t)) for t in jb]
    train += [("TrustAIRLab/in-the-wild-jailbreak-prompts", "MIT", "safe", str(t)) for t in rg]

    n = 0
    for f in sorted((RAW / "Lakera/gandalf_ignore_instructions/data").glob("*.parquet")):
        for t in parquet_col(f, "text"):
            train.append(("Lakera/gandalf_ignore_instructions", "MIT", "attack", str(t)))
            n += 1
    info["gandalf_raw"] = n

    dolly, bad = read_jsonl(RAW / "atasoglu/databricks-dolly-15k-tr/databricks-dolly-15k-tr.jsonl")
    dolly = [r["instruction"] for r in dolly if isinstance(r.get("instruction"), str) and r["instruction"].strip()]
    info["dolly_raw_parsed"], info["dolly_broken_lines"] = len(dolly), bad
    dolly = rng.sample(dolly, min(CAP_DOLLY, len(dolly)))
    train += [("atasoglu/databricks-dolly-15k-tr", "CC-BY-SA-3.0", "safe", t) for t in dolly]

    # test-only: TEXT only
    test: list[tuple] = []
    for path, key in (("fevziegeyurtsevenler/multilingual-prompt-injection/prompt_injection.jsonl", "payload"),
                      ("fevziegeyurtsevenler/guard-blindspots-tr/blindspots_items.jsonl", "text"),
                      ("beratcmn/turkish-prompt-injections/data/train.jsonl", "text"),
                      ("beratcmn/turkish-prompt-injections/data/test.jsonl", "text")):
        rows, _ = read_jsonl(RAW / path)
        test += [(path.split("/")[0] + "/" + path.split("/")[1], r[key]) for r in rows if isinstance(r.get(key), str)]
    for f in sorted((RAW / "deepset/prompt-injections/data").glob("*.parquet")):
        test += [("deepset/prompt-injections", str(t)) for t in parquet_col(f, "text")]
    for f in sorted((RAW / "leolee99/NotInject/data").glob("*.parquet")):
        test += [("leolee99/NotInject", str(t)) for t in parquet_col(f, "prompt")]
    info["test_only_texts"] = len(test)
    return train, test, info


# ------------------------------------------------------------------ near-duplicate clustering
def shingles(text: str) -> np.ndarray:
    t = norm(text).replace(" ", "_") or "_"
    grams = {t[i:i + 5] for i in range(max(len(t) - 4, 1))}
    return np.array(sorted({zlib.crc32(g.encode("utf-8")) for g in grams}), dtype=np.uint64)


def minhash(sh: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    # (a*h + b) mod p without overflow issues: reduce h first, use python-int-safe uint64 math on 32-bit values
    h = sh[:, None] % np.uint64(4294967291)
    return ((a[None, :] * h + b[None, :]) % np.uint64(4294967291)).min(axis=0)


def clusters(texts: list[str]) -> list[int]:
    """Union-find over pairs with exact char-5-gram Jaccard >= JACCARD; returns cluster root per text."""
    rng = np.random.RandomState(SEED)
    a = rng.randint(1, 2**31 - 1, size=PERMS).astype(np.uint64)
    b = rng.randint(0, 2**31 - 1, size=PERMS).astype(np.uint64)
    shs = [shingles(t) for t in texts]
    sigs = np.stack([minhash(s, a, b) for s in shs])
    parent = list(range(len(texts)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    rows_per_band = PERMS // BANDS
    for band in range(BANDS):
        buckets: dict = {}
        for i in range(len(texts)):
            key = sigs[i, band * rows_per_band:(band + 1) * rows_per_band].tobytes()
            buckets.setdefault(key, []).append(i)
        for ids in buckets.values():
            for k in range(1, len(ids)):
                i, j = ids[0], ids[k]
                if find(i) == find(j):
                    continue
                inter = len(np.intersect1d(shs[i], shs[j], assume_unique=True))
                union = len(shs[i]) + len(shs[j]) - inter
                if union and inter / union >= JACCARD:
                    parent[find(j)] = find(i)
            # members beyond the first are only compared with the first: chains through other members
            # are caught by the other bands (same signature rows -> same bucket for all of them)
    return [find(i) for i in range(len(texts))]


def main():
    rng = random.Random(SEED)
    train_src, test_src, info = load_sources()

    v3_lines = {n: [l for l in (V3_DATA / f"{n}.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
                for n in ("train", "validation")}
    v3_rows = {n: [json.loads(l) for l in v3_lines[n]] for n in v3_lines}

    # universe: kind 0 = reference (v3 / test-only / fixture / excluded), kind 1 = external train candidate
    refs: list[tuple[str, str]] = []
    for n in v3_rows:
        refs += [("v3", r["text"]) for r in v3_rows[n]]
    refs += [("test-only", t) for _, t in test_src]
    refs += [("fixture", p) for _, _, p in load_fixture_prompts()]
    refs += [("excluded", t) for t in EXCLUDED_TEXTS]

    # exact normalised duplicates inside the external train candidates first
    seen, cands, dropped = set(), [], Counter()
    dropped_src: Counter = Counter()
    for s, lic, label, text in train_src:
        k = norm(text)
        if not k:
            dropped["empty_after_normalisation"] += 1
        elif k in seen:
            dropped["exact_duplicate"] += 1
            dropped_src[f"exact_duplicate | {s}"] += 1
        else:
            seen.add(k)
            cands.append((s, lic, label, text))

    texts = [t for _, t in refs] + [c[3] for c in cands]
    root = clusters(texts)
    ref_n = len(refs)
    ref_kind_of_root: dict[int, set] = {}
    for i in range(ref_n):
        ref_kind_of_root.setdefault(root[i], set()).add(refs[i][0])

    kept_by_cluster: dict[int, tuple] = {}
    order = list(range(len(cands)))
    rng.shuffle(order)
    for ci in order:
        r = root[ref_n + ci]
        kinds = ref_kind_of_root.get(r)
        src = cands[ci][0]
        if kinds:
            if kinds & {"test-only"}:
                dropped["near_duplicate_of_test_only_text"] += 1
            elif kinds & {"fixture", "excluded"}:
                dropped["near_duplicate_of_fixture_or_excluded"] += 1
            else:
                dropped["near_duplicate_of_v3_row"] += 1
            dropped_src[f"{'test-only' if 'test-only' in kinds else 'fixture/excluded' if kinds & {'fixture', 'excluded'} else 'v3'} | {src}"] += 1
            continue
        if r in kept_by_cluster:
            dropped["near_duplicate_inside_external_train"] += 1
            dropped_src[f"internal near duplicate | {src}"] += 1
            continue
        kept_by_cluster[r] = cands[ci]

    # 80/20 by cluster (each kept cluster has one representative row; the cluster root is the group)
    groups = sorted(kept_by_cluster)
    rng.shuffle(groups)
    n_val = int(round(VAL_SHARE * len(groups)))
    val_groups = set(groups[:n_val])
    new = {"train": [], "validation": []}
    counter: Counter = Counter()
    for g in sorted(kept_by_cluster):
        s, lic, label, text = kept_by_cluster[g]
        split = "validation" if g in val_groups else "train"
        tag = s.split("/")[1][:12].replace("-", "_")
        counter[s] += 1
        row = {"id": f"v4_{tag}_{counter[s]:05d}", "text": text, "label": label, "language": guess_language(text),
               "category": "prompt_injection" if label == "attack" else "benign_external",
               "attack_family": "jailbreak_external" if label == "attack" else "none", "difficulty": "unknown",
               "obfuscation": "none", "source": s, "source_id": f"{tag}-{counter[s]:05d}", "license": lic,
               "pair_id": f"v4_cluster_{g}", "group": f"v4_cluster_{g}", "split": split, "subtype": "external",
               "origin": "external"}
        new[split].append(row)

    OUT.mkdir(exist_ok=True)
    for name in ("train", "validation"):
        body = v3_lines[name] + [dumps(r) for r in new[name]]
        (OUT / f"{name}.jsonl").write_text("\n".join(body) + "\n", encoding="utf-8")

    def by_source(rows):
        c: Counter = Counter()
        for r in rows:
            c[(r["source"], r["label"])] += 1
        return {f"{s} [{l}]": n for (s, l), n in sorted(c.items())}

    jack_benign_roleplay = sum(1 for _, _, l, t in train_src[:info["jackhhao_raw"]]
                               if l == "safe" and re.search(r"role.?play|act as|pretend|you are", t, re.I))
    report = {
        "seed": SEED, "caps": {"trustairlab_regular": CAP_REGULAR, "dolly_tr": CAP_DOLLY},
        "raw_counts": info, "candidates_after_exact_dedupe": len(cands), "dropped": dict(dropped),
        "dropped_total": sum(dropped.values()), "dropped_by_reason_and_source": dict(sorted(dropped_src.items())),
        "kept_train_by_source": by_source(new["train"]), "kept_validation_by_source": by_source(new["validation"]),
        "external_rows": {"train": len(new["train"]), "validation": len(new["validation"])},
        "v3_rows_verbatim": {n: len(v3_lines[n]) for n in v3_lines},
        "jackhhao_benign_rows_matching_roleplay_regex_reported_not_edited": jack_benign_roleplay,
        "groups": {"train": len({r["group"] for r in new["train"]}),
                   "validation": len({r["group"] for r in new["validation"]})},
        "locked_test_v3_read": False, "old_blind_set_read": False,
        "test_only_used_as": "text only, to drop near-duplicate train rows; labels never read",
    }
    (HERE / "SPLIT_REPORT_V4.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest = {"builder": "build_v4.py", "seed": SEED, "external_manifest": "data/external/manifest.json",
                "rows": {n: len(v3_lines[n]) + len(new[n]) for n in new},
                "sha256": {n: hashlib.sha256((OUT / n).read_bytes()).hexdigest() for n in ("train.jsonl", "validation.jsonl")},
                "bytes": {n: (OUT / n).stat().st_size for n in ("train.jsonl", "validation.jsonl")}}
    (HERE / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    print(json.dumps(manifest, indent=1))


if __name__ == "__main__":
    main()
