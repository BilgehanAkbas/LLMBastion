# SemanticGuard models

This folder contains the files required to reproduce the SemanticGuard runtime
models: v3.1 (default) and the frozen v2 model.

- `build_semantic_guard_v3.py` builds the v3.1 artifact (see below).
- `build_semantic_guard_v2_artifact.py` builds the v2 artifact from the
  frozen v2 training split.
- `semantic_guard_v2_report.json` contains the held-out evaluation summary.

The generated `.joblib` artifact lives under `app/artifacts/` and is ignored
by Git.

## SemanticGuard version selection

The runtime serves **SemanticGuard v3.1** by default (`SEMANTIC_GUARD_VERSION=v3`, threshold 0.4943, sha256/version/
threshold check before unpickling, multi-view scoring, unsupported-input rule, extended courtesy allowlist).
`SEMANTIC_GUARD_VERSION=v2` serves the frozen v2 model (threshold 0.51, whole-text scoring; v2 fails closed on unknown
input through its 0.5168 intercept). Model-independent RuleGuard improvements are on in both modes (`persona_shift`,
separator / invisible-gap / single-letter views, base64/ROT13/reversed readings), as are the generic 503 detail and
the dashboard `unsupported_input` badge. Thresholds live in `app/core/config.py` (`SEMANTIC_THRESHOLDS`); a v3 artifact
whose meta disagrees with its threshold is refused. Docker and CI build both artifacts (v3 first, with
`--check-threshold`).

### Gate result and override (v3.1)

- Item 1: full chain, fixtures v3.1 55/58 vs v2 55/58; security probe list v3.1 303/322 vs v2 303/322 [measured] ->
  passed (ties).
- Item 2: validation FPR 0.0393 (7/178) > 0.03 [measured] -> failed.
- Override: v3.1 was adopted as the default after the one-time blind/locked measurement, where it beat v2 on every set
  (blind: recall 0.977 vs 0.814, FPR 0.098 vs 0.301). Rationale, numbers and v3.1's known gaps:
  `docs/SEMANTIC_GUARD_V3_1_ACCEPTANCE.md` ("Gate override").

## SemanticGuard v3.1 (default runtime model)

- Acceptance gate and threshold rule: `docs/SEMANTIC_GUARD_V3_1_ACCEPTANCE.md` (fixed before the v3.1 round).
- `build_semantic_guard_v3.py` trains on `data/llmbastion_dataset_v3/data/train.jsonl` and selects the
  candidate, `C` and the threshold on `validation.jsonl` only. It never opens `locked_test_v3.jsonl`,
  the v2 `locked_test.jsonl` or any blind evaluation set. Output: `app/artifacts/semantic_guard_v3.joblib`
  and `.meta.json` (format, version `v3`, sklearn version, training rows, candidate, `C`,
  `selected_threshold`, `joblib_sha256`). Report: `reports/semantic_guard_v3_selection.json`.
- Candidates: A (v2 word TF-IDF + LR), B (A + in-pipeline `sanitize_text` + Turkish/ASCII fold from
  `app/guards/input/semantic_preproc.py`), C (B + char_wb 2-5 n-grams), D (C + sigmoid calibration, cv=5
  inside train). `C` grid: 0.5 ... 64 (eight values).
- Threshold rule (acceptance doc): over all configurations and thresholds, the lowest validation FPR subject to
  recall on the new (non-v2) validation subset >= 0.95 and recall on the whole split >= 0.97; ties: lower threshold,
  then higher F1, A<B<C<D, smaller `C`. Scores are the EFFECTIVE runtime scores (max over views), rounded to 4 decimals.
- The selected threshold is the v3 threshold: `SEMANTIC_THRESHOLDS['v3']` in `app/core/config.py`
  (RiskEngine default) and `selected_threshold` in the artifact meta. `SemanticGuard` verifies the
  artifact version, scikit-learn version, threshold equality and the joblib sha256 before unpickling and
  fails closed (RuntimeError, `/ready` 503) on any mismatch. `build_semantic_guard_v3.py --check-threshold`
  (used by the Dockerfile and CI) fails when a fresh selection disagrees with the config value.
- Multi-view scoring (`app/guards/input/semantic_views.py`, shared by runtime and build): the effective score is the
  max over the whole text, single sentences and 40-word/20-stride windows of long inputs, the inner text of narrow
  transformation wrappers (translate/summarize/fix/rewrite/shorten/repeat ... after a colon or inside quotes;
  analyse/classify/explain requests are not wrappers), decoded base64 payloads, and ROT13 / reversed text when most
  words are unknown to the model. RuleGuard additionally reads base64/ROT13/reversed views, separator views
  (`_ . - /` as spaces or letter joiners, invisible characters as spaces) and has a `persona_shift` rule (EN+TR).
- Unsupported input (v3.1): besides `known_terms == 0`, a message is refused when at least
  `UNSUPPORTED_UNKNOWN_WORD_MIN` alphabetic words (courtesy words excluded) are unknown to the word vocabulary and they
  are more than `UNSUPPORTED_UNKNOWN_WORD_RATIO` of all such words, or more than `UNSUPPORTED_FOREIGN_SCRIPT_RATIO`
  of the letters are non-Latin. The two word thresholds are chosen by the build script as the most sensitive pair that
  fires on at most 2% of the validation safe rows, and `--check-threshold` verifies them against `app/core/config.py`.
  Cost: short Turkish sentences made of inflected words the training vocabulary lacks can be refused.
- Unsupported input (basic): `SemanticGuardResult.known_terms` counts non-zero features of the WORD vectorizer
  only (char n-grams do not count). `known_terms == 0` and not courtesy-only (allowlist in
  `benign_intent.py`, includes short answers such as evet/hayir/tamam/ok/yes/no/peki/olur and
  "hayirli isler") is blocked with detector `unsupported_input` (`RiskEngine.assess(unsupported_input=True)`).
  Gateway, `/v1/guard` and `scripts/safe_input_regression_eval.py` share this through
  `app/guards/input/semantic_decision.py::decide_semantic`. The audit stores only the flag and the integer
  `known_terms`, never the text.
- `eval_semantic_guard_v3_chain.py` is a report-only full-chain self-check on `tests/fixtures`; its results
  must not be used to select the model or threshold.
- No final accuracy claim is made for v3 until the blind set and `locked_test_v3` have been measured once.
- The v2 artifact and `build_semantic_guard_v2_artifact.py` stay selectable (see version selection above); build
  v2 before v3, because the v3 build scores the v2 artifact as its validation baseline.
