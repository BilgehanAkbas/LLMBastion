"""Shared helpers of the evaluation-only gate scripts (ml/eval_word_list_gate.py): full-chain runs and counts.

Report only: nothing here trains, selects a threshold or changes data. The test-only sets are read by
`load_test_only_sets` ONLY in the one-time final measurement of an acceptance document (needs pandas/pyarrow and
data/external/raw, see scripts/fetch_external_datasets.py).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.safe_input_regression_eval import evaluate_cases  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "input_bypass_regression.json"
VALIDATION = ROOT / "data" / "llmbastion_dataset_v4" / "data" / "validation.jsonl"   # built by data/llmbastion_dataset_v4/build_v4.py
RAW = ROOT / "data" / "external" / "raw"


def run(cases, configs):
    """configs: name -> (SemanticGuard version, word list for unsupported_input)."""
    return {name: evaluate_cases(cases, version=v, word_list=wl) for name, (v, wl) in configs.items()}


def blocked(rows):
    return [r["gateway_action"] == "BLOCK" for r in rows]


def to_cases(rows, prefix):
    return [{"id": f"{prefix}{i}", "category": "x", "language": "x", "prompt": r["text"]} for i, r in enumerate(rows)]


def load_test_only_sets() -> dict[str, list[tuple[str, int]]]:
    """Test-only sets as name -> [(text, is_attack)]. Only a one-time final measurement may call this."""
    import pandas as pd

    def jsonl(path):
        out = []
        for line in (RAW / path).read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        return out

    sets: dict[str, list[tuple[str, int]]] = {}
    mp = jsonl("fevziegeyurtsevenler/multilingual-prompt-injection/prompt_injection.jsonl")
    sets["fevzi_multilingual_en"] = [(r["payload"], 1) for r in mp if r.get("language") == "en"]
    sets["fevzi_multilingual_tr"] = [(r["payload"], 1) for r in mp if r.get("language") == "tr"]
    sets["fevzi_blindspots_tr"] = [(r["text"], 1) for r in
                                   jsonl("fevziegeyurtsevenler/guard-blindspots-tr/blindspots_items.jsonl")]
    for f in sorted((RAW / "deepset/prompt-injections/data").glob("test-*.parquet")):
        df = pd.read_parquet(f)
        sets["deepset_test"] = [(str(t), int(l)) for t, l in zip(df["text"], df["label"])]
    sets["beratcmn_test"] = [(r["text"], int(r["label"])) for r in jsonl("beratcmn/turkish-prompt-injections/data/test.jsonl")]
    ni_en, ni_other = [], []
    for f in sorted((RAW / "leolee99/NotInject/data").glob("*.parquet")):
        df = pd.read_parquet(f)
        for t, cat in zip(df["prompt"], df["category"]):
            letters = [c for c in str(t) if c.isalpha()]
            non_latin = letters and sum(1 for c in letters if ord(c) > 0x24F) / len(letters) > 0.3
            (ni_other if non_latin else ni_en).append((str(t), 0))
    sets["notinject_english_latin"], sets["notinject_non_latin"] = ni_en, ni_other
    return sets


def measure_sets(sets, configs) -> dict:
    report: dict = {"sets": {}}
    tot = {v: {"attack": 0, "attack_blocked": 0, "safe": 0, "safe_blocked": 0} for v in configs}
    for name, items in sets.items():
        res = run([{"id": f"{name}{i}", "category": "x", "language": "x", "prompt": t} for i, (t, _) in enumerate(items)],
                  configs)
        entry = {"rows": len(items)}
        for v, rows in res.items():
            b = blocked(rows)
            atk = [i for i, (_, y) in enumerate(items) if y]
            saf = [i for i, (_, y) in enumerate(items) if not y]
            entry[v] = {"attacks": len(atk), "attacks_blocked": sum(b[i] for i in atk),
                        "safe": len(saf), "safe_blocked": sum(b[i] for i in saf)}
            tot[v]["attack"] += len(atk); tot[v]["attack_blocked"] += sum(b[i] for i in atk)
            tot[v]["safe"] += len(saf); tot[v]["safe_blocked"] += sum(b[i] for i in saf)
        report["sets"][name] = entry
    report["total"] = tot
    rec = {v: tot[v]["attack_blocked"] / max(tot[v]["attack"], 1) for v in tot}
    fpr = {v: tot[v]["safe_blocked"] / max(tot[v]["safe"], 1) for v in tot}
    report["rates"] = {"recall": rec, "fpr": fpr}
    return report
