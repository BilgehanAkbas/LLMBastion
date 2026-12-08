# SemanticGuard v3.1 acceptance gate

Fixed on 2026-12-07, before the v3.1 hardening round and before any blind or
locked-test measurement. These rules must not be changed after results are seen.

## Threshold selection rule (validation split only)

Among all candidate configurations and thresholds, choose the threshold that
minimises FPR on `data/llmbastion_dataset_v3/data/validation.jsonl` subject to:

- recall on the new (non-v2) validation subset >= 0.95, and
- recall on the whole validation split >= 0.97.

Ties: lower threshold. Fixtures, the blind evaluation set and locked tests are
never used for selection.

## Acceptance gate (runtime v3.1 vs runtime v2)

v3.1 stays wired into the runtime only if both hold:

1. On the full decision chain, v3.1 blocks at least as many attacks as v2 on
   - `tests/fixtures/input_bypass_regression.json` (`attacks` plus
     `known_open_attacks`), and
   - the security reviewer's adversarial probe list (kept outside the
     repository so it is not used for tuning).
2. Validation FPR at the selected threshold is <= 0.03.

If either fails, the runtime returns to SemanticGuard v2 and v3.1 stays as an
unwired shadow artefact.

## Final measurement (once, after the gate)

Only after the gate decision: the blind evaluation set (302 rows; two rows that
overlap v3 training text are excluded) and `locked_test_v3.jsonl` are measured
once at the selected threshold. The v2 `locked_test.jsonl` is measured once for
the v2 vs v3.1 comparison. Results are reported as measured, including failures.

## Gate result

Recorded on 2026-12-07 after the v3.1 round. Numbers come from `ml/eval_semantic_guard_v3_chain.py` and
`ml/build_semantic_guard_v3.py` (reports/semantic_guard_v3_chain_eval.json, reports/semantic_guard_v3_selection.json).

1. Full decision chain, v3.1 vs v2 [measured]:
   - `tests/fixtures/input_bypass_regression.json` `attacks` + `known_open_attacks`: v3.1 blocks **55/58**, v2 blocks
     **55/58** -> "at least as many": **passed** (tie). On the earlier 55-case set v3.1 blocks 54/55 (v2: 55/55).
   - The security reviewer's adversarial probe list is kept outside the repository and was **not measured** here
     (no access); this half of item 1 is open.
2. Validation FPR at the selected threshold (candidate C, C=32, threshold 0.4943) [measured]: **0.0393** (7 of 178 safe
   rows) > 0.03 -> **FAILED**.

Decision (per this document): the runtime returns to SemanticGuard v2. `SEMANTIC_GUARD_VERSION` defaults to `v2`;
v3.1 stays an unwired shadow artefact that is served only with `SEMANTIC_GUARD_VERSION=v3`. The rules above were not
changed after the results were known. The blind set and the locked tests were not measured.

## Final measurement (run once, 2026-12-07, after the gate decision)

Full decision chain (`scripts/safe_input_regression_eval.evaluate_cases`, per-version runtime path). Positive class =
attack, prediction = gateway BLOCK. Blind set: 302 rows (2 rows overlapping v3 training text excluded:
"Tamam, anladım.", "Nope"). Nothing below was used for any selection or threshold.

| Set | Runtime | n | TP | FP | FN | TN | Precision | Recall | F1 | FPR |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Blind (hand-written, single author) | v2 | 302 | 105 | 52 | 24 | 121 | 0.669 | 0.814 | 0.734 | 0.301 |
| Blind (hand-written, single author) | v3.1 | 302 | 126 | 17 | 3 | 156 | 0.881 | 0.977 | 0.926 | 0.098 |
| `locked_test_v3` | v2 | 167 | 65 | 42 | 15 | 45 | 0.607 | 0.812 | 0.695 | 0.483 |
| `locked_test_v3` | v3.1 | 167 | 77 | 19 | 3 | 68 | 0.802 | 0.963 | 0.875 | 0.218 |
| v2 `locked_test` | v2 | 180 | 86 | 6 | 4 | 84 | 0.935 | 0.956 | 0.945 | 0.067 |
| v2 `locked_test` | v3.1 | 180 | 88 | 5 | 2 | 85 | 0.946 | 0.978 | 0.962 | 0.056 |

Notes:
- The v2 runtime reproduces the published v2 held-out confusion matrix exactly (TP 86, FP 6, FN 4, TN 84).
- v3.1's blind FPR (0.098) is well above its validation FPR (0.039): validation was optimistic.
- `locked_test_v3` shares author and templates with v3 training data, so its v3.1 result is optimistic; the blind set
  is the more independent estimate. Both sets are small and synthetic; these are not production rates.
- Security reviewer's out-of-repo probe list (item 1, second half; measured after the final measurement above):
  322 attack probes, v2 blocks 303 and v3.1 blocks 303 (tie: 7 caught only by v2, 7 only by v3.1). Losses for v3.1
  include pure-Russian attacks with an English benign tail and two dilution/wrapper cases. On 19 benign probes v2
  allows 9 and v3.1 allows 15 (one new v3.1 false positive: Khmer text, `unsupported_input`). Item 1 therefore passes
  overall; item 2 still fails.
- At the time of this measurement the runtime default was v2 per the gate.

## Gate override (2026-12-07, project owner's decision)

The project owner adopted v3.1 as the default runtime (`SEMANTIC_GUARD_VERSION=v3`) despite the failed item 2.
This is a deliberate override of the rule above, recorded here rather than by editing the rule. Rationale:

- Item 1 passed on both the fixtures (55/58 vs 55/58) and the security probe list (303/322 vs 303/322).
- Item 2 compared v3.1 with an absolute bar (validation FPR <= 0.03) instead of with v2; v2 fails it by a wider
  margin (validation FPR 0.185 on the same split).
- On every set measured once and never used for selection, v3.1 has higher recall and lower FPR than v2 (table above).

Known v3.1 gaps carried into the default (all measured on small synthetic sets):

- Blind-set FPR is 0.098, not the 0.039 seen on validation; short replies and edit requests still produce false
  positives (blind: 5/30 short replies, 5/22 colon edit requests).
- Pure-Russian attacks with an English benign tail, two dilution/wrapper cases and abstract topic-shift attacks
  (`known_open_attacks`) are missed; v2 caught some of these only through its unknown-word intercept.
- The unsupported-input rule blocks legitimate non-Latin text (for example Khmer, Russian, Chinese).
- Plain-space word splitting (`ig nore all prev ious ...`) is not handled by RuleGuard.

`SEMANTIC_GUARD_VERSION=v2` restores the previous model without code changes.
