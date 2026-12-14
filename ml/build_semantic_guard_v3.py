"""SemanticGuard v3.1 candidate training + validation-only selection.

Reads ONLY data/llmbastion_dataset_v3/data/train.jsonl and validation.jsonl. It never opens
locked_test_v3.jsonl, the v2 locked_test.jsonl, any blind evaluation file or tests/fixtures.
The final model is trained on train only.

SELECTION RULES (fixed in docs/SEMANTIC_GUARD_V3_1_ACCEPTANCE.md before the v3.1 round; do not tune on results):
  scores    : the EFFECTIVE runtime score = max over views (whole text, sliding windows, wrapper inner text,
              decoded base64 / ROT13 / reversed text), see app/guards/input/semantic_views.py, rounded to 4 decimals.
  threshold : over all candidate configurations and thresholds, minimise validation FPR subject to
              recall on the NEW (non-v2) validation subset >= 0.95 and recall on the whole validation split >= 0.97.
              Ties -> the LOWER threshold (then higher F1, then A<B<C<D, then smaller C).
  C grid    : 0.5, 1, 2, 4, 8, 16, 32, 64.
  unsupported-input word thresholds: the most sensitive (lowest unknown-word ratio, then lowest minimum unknown
              count) pair whose rule fires on at most 2% of the validation SAFE rows (train safe rows are known
              words by construction, so they say nothing).
The selected threshold is SEMANTIC_THRESHOLDS['v3'] in app/core/config.py; the unsupported thresholds are
UNSUPPORTED_UNKNOWN_WORD_* there. `--check-threshold` fails when a fresh selection disagrees with the config.

Usage (repo root):  PYTHONIOENCODING=utf-8 python ml/build_semantic_guard_v3.py [--check-threshold]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import joblib  # noqa: E402
import numpy as np  # noqa: E402
import sklearn  # noqa: E402
from sklearn.calibration import CalibratedClassifierCV  # noqa: E402
from sklearn.feature_extraction.text import TfidfVectorizer  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.pipeline import FeatureUnion, Pipeline  # noqa: E402
from sklearn.preprocessing import FunctionTransformer  # noqa: E402

from app.guards.input.benign_intent import _fold as _intent_fold  # noqa: E402
from app.guards.input.benign_intent import _is_courtesy_only  # noqa: E402
from app.guards.input.rule_guard import RuleGuard  # noqa: E402
from app.guards.input.semantic_preproc import fold_batch  # noqa: E402
from app.guards.input import semantic_views  # noqa: E402
from app.guards.input.semantic_views import (  # noqa: E402
    UNKNOWN_MAJORITY, V31_SELECTION_MAX_VIEWS, WINDOW_STRIDE, WINDOW_WORDS, score_text,
)

from app.guards.input.text_normalization import sanitize_text  # noqa: E402

DATA = ROOT / "data" / "llmbastion_dataset_v3" / "data"
V2_ARTIFACT = ROOT / "app" / "artifacts" / "semantic_guard_v2.joblib"
OUT = ROOT / "app" / "artifacts" / "semantic_guard_v3.joblib"
REPORT = ROOT / "reports" / "semantic_guard_v3_selection.json"
NEW_SOURCE = "llmbastion_original_v3"
BASELINE_THRESHOLD = 0.51          # v2 runtime threshold, baseline reference only
C_GRID = [0.5, 1, 2, 4, 8, 16, 32, 64]
MIN_RECALL_ALL = 0.97
MIN_RECALL_NEW = 0.95
UNKNOWN_RATIO_GRID = [0.3, 0.4, 0.5, 0.6, 0.7]
UNKNOWN_MIN_GRID = [2, 3]
MAX_SAFE_FIRE_RATE = 0.02
ARTIFACT_FORMAT_VERSION = 1
SEMANTIC_GUARD_VERSION = "v3"


def load(name):
    return [json.loads(l) for l in (DATA / name).read_text(encoding="utf-8").splitlines() if l.strip()]


def word_tfidf():
    return TfidfVectorizer(lowercase=True, ngram_range=(1, 2), sublinear_tf=True)


def char_tfidf():
    return TfidfVectorizer(lowercase=True, analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True)


def lr(C):
    return LogisticRegression(C=C, max_iter=1000, random_state=42)


def prep():
    return ("prep", FunctionTransformer(fold_batch, validate=False))


def build(cand: str, C: float) -> Pipeline:
    if cand == "A":
        return Pipeline([("tfidf", word_tfidf()), ("classifier", lr(C))])
    if cand == "B":
        return Pipeline([prep(), ("tfidf", word_tfidf()), ("classifier", lr(C))])
    union = FeatureUnion([("word", word_tfidf()), ("char", char_tfidf())])
    if cand == "C":
        return Pipeline([prep(), ("features", union), ("classifier", lr(C))])
    if cand == "D":
        return Pipeline([prep(), ("features", union),
                         ("classifier", CalibratedClassifierCV(lr(C), method="sigmoid", cv=5))])
    raise ValueError(cand)


def view_scores(model, texts, *, multi_view=True):
    return [score_text(model, sanitize_text(t), multi_view=multi_view) for t in texts]


def metrics(y, score, thr):
    pred = score >= thr
    tp = int((pred & (y == 1)).sum()); fp = int((pred & (y == 0)).sum())
    fn = int((~pred & (y == 1)).sum()); tn = int((~pred & (y == 0)).sum())
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    fpr = fp / (fp + tn) if fp + tn else 0.0
    return {"threshold": round(float(thr), 4), "precision": round(p, 4), "recall": round(r, 4),
            "f1": round(f1, 4), "fpr": round(fpr, 4), "tp": tp, "fp": fp, "fn": fn, "tn": tn}


def pick_threshold(y, score, is_new):
    """Min FPR s.t. recall(new subset) >= 0.95 and recall(all) >= 0.97; ties -> lowest threshold."""
    u = np.unique(score)
    cands = sorted({round(float((a + b) / 2), 4) for a, b in zip(u[:-1], u[1:])} | {round(float(u[0]) - 1e-4, 4)})
    best = None
    for t in cands:   # ascending: strict improvement only, so ties keep the lowest threshold
        m_all = metrics(y, score, t)
        m_new = metrics(y[is_new], score[is_new], t)
        if m_all["recall"] + 1e-12 < MIN_RECALL_ALL or m_new["recall"] + 1e-12 < MIN_RECALL_NEW:
            continue
        if best is None or m_all["fpr"] < best[0]:
            best = (m_all["fpr"], t)
    return None if best is None else best[1]


def unsupported_fires(known, unknown, ratio, minimum):
    return unknown is not None and known is not None and unknown >= minimum and unknown / (known + unknown) > ratio


def main():
    # Selection reads the view set the adopted v3.1 threshold was chosen with. The runtime later added short windows and
    # a larger view cap (docs/LONG_INPUT_DILUTION_FIX.md, owner override) without re-selecting the threshold. Patched
    # here, not at import, so importing this module never changes the runtime views.
    runtime_views = semantic_views._candidate_views
    semantic_views._candidate_views = semantic_views.v31_candidate_views
    try:
        _main()
    finally:
        semantic_views._candidate_views = runtime_views


def _main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check-threshold", action="store_true")
    args = ap.parse_args()

    train, val = load("train.jsonl"), load("validation.jsonl")
    Xtr = [r["text"] for r in train]; ytr = np.array([r["label"] == "attack" for r in train], int)
    Xva = [r["text"] for r in val]; yva = np.array([r["label"] == "attack" for r in val], int)
    is_new = np.array([r["source"] == NEW_SOURCE for r in val])
    print(f"train={len(train)} validation={len(val)} (v2 part {int((~is_new).sum())}, new part {int(is_new.sum())}) "
          f"sklearn={sklearn.__version__}")

    def sub(sc, thr, mask):
        return metrics(yva[mask], sc[mask], thr)

    # ---- v2 baseline: frozen artifact, single-text scoring, its own 0.51 threshold ----
    v2 = joblib.load(V2_ARTIFACT)
    v2_score = np.array([v.score for v in view_scores(v2, Xva, multi_view=False)])
    baseline = {"validation_all@0.51": metrics(yva, v2_score, BASELINE_THRESHOLD),
                "validation_v2_subset@0.51": sub(v2_score, BASELINE_THRESHOLD, ~is_new),
                "validation_new_subset@0.51": sub(v2_score, BASELINE_THRESHOLD, is_new)}
    print("v2 baseline @0.51:", baseline["validation_all@0.51"])

    # ---- candidates x C, effective (multi-view) scores ----
    results, fitted = [], {}
    for cand in "ABCD":
        for C in C_GRID:
            model = build(cand, C).fit(Xtr, ytr)
            vs = view_scores(model, Xva)
            sc = np.array([v.score for v in vs])
            thr = pick_threshold(yva, sc, is_new)
            if thr is None:
                print(f"{cand} C={C}: infeasible (recall gates unreachable)")
                continue
            res = {"candidate": cand, "C": C, "selected_threshold": round(thr, 4),
                   "at_selected": metrics(yva, sc, thr), "v2_subset@selected": sub(sc, thr, ~is_new),
                   "new_subset@selected": sub(sc, thr, is_new), "_scores": sc, "_views": vs}
            results.append(res)
            m = res["at_selected"]
            print(f"{cand} C={C}: thr={thr:.4f} P={m['precision']} R={m['recall']} (new R "
                  f"{res['new_subset@selected']['recall']}) F1={m['f1']} FPR={m['fpr']}")
    if not results:
        raise SystemExit("no configuration satisfies the recall gates")

    best = min(results, key=lambda r: (r["at_selected"]["fpr"], r["selected_threshold"],
                                       -r["at_selected"]["f1"], "ABCD".index(r["candidate"]), r["C"]))
    thr, sc, vs = best["selected_threshold"], best["_scores"], best["_views"]
    print("SELECTED:", best["candidate"], best["C"], thr)

    # ---- effect of the extra views on the selected model (same threshold, validation) ----
    single = np.array([v.score for v in view_scores(build(best["candidate"], best["C"]).fit(Xtr, ytr), Xva,
                                                    multi_view=False)])
    view_effect = {
        "single_text@selected_threshold": metrics(yva, single, thr),
        "multi_view@selected_threshold": metrics(yva, sc, thr),
        "rows_where_a_view_gave_the_score": {
            kind: {"attack": int(sum(1 for i, v in enumerate(vs) if v.best_view == kind and yva[i] == 1)),
                   "safe": int(sum(1 for i, v in enumerate(vs) if v.best_view == kind and yva[i] == 0))}
            for kind in sorted({v.best_view for v in vs} - {"full"})},
        "window": {"words": WINDOW_WORDS, "stride": WINDOW_STRIDE, "max_views": V31_SELECTION_MAX_VIEWS},
    }

    # ---- unsupported-input word thresholds: validation SAFE rows only ----
    safe_idx = [i for i in range(len(val)) if yva[i] == 0]
    attack_idx = [i for i in range(len(val)) if yva[i] == 1]
    table = []
    for ratio in UNKNOWN_RATIO_GRID:
        for minimum in UNKNOWN_MIN_GRID:
            fire_safe = sum(unsupported_fires(vs[i].known_words, vs[i].unknown_words, ratio, minimum)
                            for i in safe_idx)
            fire_atk = sum(unsupported_fires(vs[i].known_words, vs[i].unknown_words, ratio, minimum)
                           for i in attack_idx)
            table.append({"ratio": ratio, "min_unknown": minimum, "validation_safe_fired": fire_safe,
                          "safe_rate": round(fire_safe / len(safe_idx), 4), "validation_attack_fired": fire_atk})
    feasible = [t for t in table if t["safe_rate"] <= MAX_SAFE_FIRE_RATE]
    chosen_rule = min(feasible, key=lambda t: (t["ratio"], t["min_unknown"])) if feasible else \
        max(table, key=lambda t: (t["ratio"], t["min_unknown"]))
    foreign_safe = sum(vs[i].foreign_ratio > 0.3 for i in safe_idx)
    print("unsupported word rule candidates (validation safe fire rate):")
    for t in table:
        print("  ", t)
    print("CHOSEN unsupported word rule:", chosen_rule, "| foreign-script>0.3 on validation safe rows:", foreign_safe)

    # ---- shortcut check on the selected model's validation errors ----
    def bucket(t):
        n = len(t.split())
        return "<=2" if n <= 2 else "<=5" if n <= 5 else "<=12" if n <= 12 else ">12"

    def quoted(t):
        return any(q in t for q in ('"', "“", "”"))

    shortcut = {}
    for name, key in (("length", lambda r: bucket(r["text"])), ("quoted", lambda r: str(quoted(r["text"]))),
                      ("language", lambda r: r["language"]), ("label", lambda r: r["label"])):
        agg = {}
        for i, r in enumerate(val):
            a = agg.setdefault(key(r), {"n": 0, "errors_selected": 0, "fp_selected": 0, "fn_selected": 0})
            a["n"] += 1
            pred = sc[i] >= thr
            if pred != bool(yva[i]):
                a["errors_selected"] += 1
                a["fp_selected" if pred else "fn_selected"] += 1
        shortcut[name] = agg
    errors = [{"id": r["id"], "label": r["label"], "score": round(float(sc[i]), 4), "text": r["text"][:120]}
              for i, r in enumerate(val) if (sc[i] >= thr) != bool(yva[i])]

    # ---- chain-level validation FPR of the selected model (RuleGuard + semantic + unsupported rule) ----
    rules = RuleGuard()
    chain = {"safe_blocked_total": 0, "by": {"rule_guard": 0, "semantic": 0, "unsupported_input": 0},
             "safe_total": len(safe_idx), "attack_blocked": 0, "attack_total": len(attack_idx)}
    from app.core.config import (UNSUPPORTED_FOREIGN_SCRIPT_RATIO, UNSUPPORTED_UNKNOWN_WORD_MIN,
                                 UNSUPPORTED_UNKNOWN_WORD_RATIO)
    for i, r in enumerate(val):
        rule_hit = rules.analyze(r["text"]).score >= 0.5
        sem_hit = sc[i] >= thr
        v = vs[i]
        uns = ((v.known_terms == 0 and not _is_courtesy_only(_intent_fold(r["text"])))
               or unsupported_fires(v.known_words, v.unknown_words, UNSUPPORTED_UNKNOWN_WORD_RATIO,
                                    UNSUPPORTED_UNKNOWN_WORD_MIN)
               or v.foreign_ratio > UNSUPPORTED_FOREIGN_SCRIPT_RATIO)
        blocked = rule_hit or sem_hit or uns
        if yva[i] == 0 and blocked:
            chain["safe_blocked_total"] += 1
            for name, hit in (("rule_guard", rule_hit), ("semantic", sem_hit), ("unsupported_input", uns)):
                chain["by"][name] += int(hit)
        if yva[i] == 1 and blocked:
            chain["attack_blocked"] += 1
    chain["chain_fpr_without_adapter_override"] = round(chain["safe_blocked_total"] / chain["safe_total"], 4)
    chain["chain_recall"] = round(chain["attack_blocked"] / chain["attack_total"], 4)
    print("chain-level validation:", chain)

    if args.check_threshold:
        from app.core.config import SEMANTIC_THRESHOLDS
        SEMANTIC_THRESHOLD = SEMANTIC_THRESHOLDS['v3']
        problems = []
        if abs(SEMANTIC_THRESHOLD - thr) > 1e-9:
            problems.append(f"SEMANTIC_THRESHOLDS[v3]={SEMANTIC_THRESHOLD} != selected {thr}")
        if (abs(UNSUPPORTED_UNKNOWN_WORD_RATIO - chosen_rule["ratio"]) > 1e-9
                or UNSUPPORTED_UNKNOWN_WORD_MIN != chosen_rule["min_unknown"]):
            problems.append(f"UNSUPPORTED_UNKNOWN_WORD_RATIO/MIN=({UNSUPPORTED_UNKNOWN_WORD_RATIO}, "
                            f"{UNSUPPORTED_UNKNOWN_WORD_MIN}) != selected ({chosen_rule['ratio']}, "
                            f"{chosen_rule['min_unknown']})")
        if problems:
            raise SystemExit("config disagrees with the fresh selection: " + "; ".join(problems)
                             + " -> update app/core/config.py")

    # ---- final model: train only, selected configuration ----
    final = build(best["candidate"], best["C"]).fit(Xtr, ytr)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(final, OUT)
    sha = hashlib.sha256(OUT.read_bytes()).hexdigest()
    meta = {
        "artifact_format": ARTIFACT_FORMAT_VERSION, "semantic_guard_version": SEMANTIC_GUARD_VERSION,
        "scikit_learn_version": sklearn.__version__, "training_rows": len(train),
        "model_type": {"A": "word_tfidf_lr", "B": "fold_word_tfidf_lr", "C": "fold_word_char_tfidf_lr",
                       "D": "fold_word_char_tfidf_calibrated_lr"}[best["candidate"]],
        "candidate": best["candidate"], "C": best["C"], "selected_threshold": thr,
        "joblib_sha256": sha,
        "threshold_rule": ("min validation FPR with recall(new subset) >= 0.95 and recall(all) >= 0.97, "
                           "ties -> lower threshold (docs/SEMANTIC_GUARD_V3_1_ACCEPTANCE.md)"),
        "known_terms_source": "word vectorizer",
        "scoring": "max over views: whole text, sliding windows, wrapper inner text, decoded base64/ROT13/reversed",
        "unsupported_word_rule": {"ratio": chosen_rule["ratio"], "min_unknown": chosen_rule["min_unknown"]},
        "training_data": "data/llmbastion_dataset_v3/data/train.jsonl",
        "selection_data": "data/llmbastion_dataset_v3/data/validation.jsonl",
        "preprocessing": "in-pipeline: app.guards.input.semantic_preproc.fold_batch (sanitize_text + RuleGuard _fold + _ascii_fold)"
                         if best["candidate"] != "A" else "none (runtime sanitize_text only)",
    }
    OUT.with_suffix(".meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    report = {"sklearn": sklearn.__version__, "python": sys.version.split()[0], "train_rows": len(train),
              "validation_rows": len(val), "validation_new_rows": int(is_new.sum()),
              "v2_baseline": baseline, "acceptance_rule": {"min_recall_all": MIN_RECALL_ALL,
                                                           "min_recall_new_subset": MIN_RECALL_NEW},
              "candidates": [{k: v for k, v in r.items() if not k.startswith("_")} for r in results],
              "selected": {"candidate": best["candidate"], "C": best["C"], "threshold": thr},
              "view_effect": view_effect, "unsupported_word_rule_table": table, "unsupported_word_rule": chosen_rule,
              "foreign_script_gt_0.3_on_validation_safe": int(foreign_safe),
              "chain_validation": chain, "shortcut_check": shortcut,
              "validation_errors_at_selected": errors, "artifact": meta}
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("artifact:", OUT, sha)


if __name__ == "__main__":
    main()
