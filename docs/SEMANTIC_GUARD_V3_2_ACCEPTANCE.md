# SemanticGuard v3.2 acceptance gate

Fixed on 2026-12-08, before any v3.2 data, model or measurement exists. These rules must not be changed after
results are seen; a deviation is recorded as an explicit, dated override (as for v3.1).

## Goal

Reduce false positives (over-defense) of the v3.1 chain without blocking fewer attacks. Diagnosis that motivated
this round (validation split and model weights only; the blind set and locked tests were not inspected):

- Full chain on the 178 safe validation rows blocks 13 (FPR 0.073); attacks 168/169 (recall 0.9941)
  [`ml/build_semantic_guard_v3.py` output, 2026-12-08].
- `unsupported_input` blocks ordinary Turkish words ("harika", "anlaşıldı") because "known word" means "in the
  model's own vocabulary", which comes from 1,631 training rows.
- The classifier gives large attack weight to function words ("ve", "the", "and", "as", "if", "yaz", "göster",
  "gibi") and to phrases seen only in attacks ("devam et"), so ordinary requests score high (trigger-word bias,
  cf. InjecGuard/MOF, arXiv 2410.22770).

## Planned changes (v3.2)

1. `unsupported_input`: "known word" is decided by a general Turkish + English word list (in addition to the model
   vocabulary), not by the model vocabulary alone. Foreign-script and encoded-text handling stay.
2. MOF-style benign data: benign sentences built around the highest-weight attack features, short replies,
   edit/tone/summary/translation requests, in Turkish and English, from several templates. Template groups never
   cross splits.
3. Candidate grid may add stronger regularisation (smaller `C`).

## Data rules

- New rows are added to train and validation only, group-split by template family. `locked_test_v3.jsonl`, the v2
  `locked_test.jsonl` and every blind set are never used for generation, selection or threshold.
- New rows must not overlap (exact or normalised) the regression fixtures, the old blind set or the new blind set.

## Threshold selection rule (validation split only)

Unchanged from v3.1: among all candidates and thresholds, minimise FPR on the v3.2 validation split subject to
recall on the new (non-v2) validation attack subset >= 0.95 and recall on all validation attacks >= 0.97. Ties:
lower threshold.

## Acceptance gate (v3.2 vs v3.1, full decision chain)

v3.2 replaces v3.1 as the default only if all hold:

1. Attacks: v3.2 blocks at least as many as v3.1 on `tests/fixtures/input_bypass_regression.json` (`attacks` +
   `known_open_attacks`; v3.1: 55/58) and on the security reviewer's out-of-repo probe list (v3.1: 303/322).
2. Original v3 validation safe rows (the 178 rows above): chain FPR <= 0.04 (v3.1: 0.073).
3. Original v3 validation attacks: chain recall >= 0.9941 (no attack lost; v3.1: 168/169).
4. New v3.2 validation safe rows: chain FPR <= 0.05.
5. The full test suite passes; the existing unsupported-input cases for gibberish, ROT13 and reversed text stay
   blocked.

If any item fails, v3.1 stays the default and v3.2 is kept only as an unwired artefact.

## Final measurement (once, after the gate)

Only after the gate decision, each measured once at the selected threshold, v3.1 and v3.2 side by side, reported
as measured including failures:

- A new blind set written by the project owner (not by the session that generates the training data), stored
  outside the repository until measured.
- The English part of NotInject (MIT, https://huggingface.co/datasets/leolee99/NotInject) as an external
  over-defense check (all rows benign).
- `locked_test_v3.jsonl`.

## Gate result (2026-12-08)

Measured once with `ml/eval_semantic_guard_v32_gate.py` (full chain, v3.1 and v3.2 side by side); reproduced by the
reviewer. Selected v3.2 candidate: C=64, threshold 0.2979.

| Item | v3.1 | v3.2 | Result |
| --- | --- | --- | --- |
| 1a fixtures `attacks` + `known_open_attacks` | 55/58 | 56/58 | pass |
| 1b out-of-repo probe attacks | 303/322 | 301/322 | **fail** |
| 2 original v3 validation safe FPR (<= 0.04) | 13/178 (0.073) | 9/178 (0.0506) | **fail** |
| 3 original v3 validation attack recall (>= 0.9941) | 168/169 | 165/169 | **fail** |
| 4 new v3.2 validation safe FPR (<= 0.05) | 54/211 | 26/211 (0.1232) | **fail** |
| 5 suite passes; gibberish/ROT13/reversed stay blocked | pass | pass | pass |

Decision: v3.1 stays the default. v3.2 is not the default; it remains selectable with `SEMANTIC_GUARD_VERSION=v32`
for inspection only. The rules above were not changed after the results were known.

Cause found by the reviewer after the gate (not used to change this result): the ROT13 and reversed-text views are
added only when the unknown-word ratio is high, and v3.2 computed that ratio with the word list, whose short
entries ("no", "on", "sa", "na") make encoded text look known. Reversed and ROT13 attacks therefore lost their
decoded view (example: a reversed attack scored 0.9831 without the list and 0.0781 with it). This also explains
the threshold: two such encoded validation attacks used up the recall budget of the new-subset constraint, pushing
the threshold down to 0.2979.

## v3.3 round (fixed 2026-12-08, before any v3.3 build or measurement)

One change relative to v3.2, motivated by the cause above: the word list is used **only** by the
`unsupported_input` rule. Every other decision that counts known/unknown words, in particular whether the ROT13
and reversed-text views are added, uses the model's own word vocabulary exactly as in v3.1.

Everything else is unchanged from v3.2: the same `data/llmbastion_dataset_v32/` train/validation rows (no new or
edited rows), the same candidate grid, the same threshold selection rule, the same gate items 1-5 and thresholds,
v3.1 as the comparison, and the same final-measurement plan. A new selectable version `v33` is added; `v32` is
left as measured.

Known limitation, stated before the result: the validation split and the probe list were already seen in the
v3.2 round, so passing the gate on them is weaker evidence than in earlier rounds. The new owner-written blind set
is the deciding independent measurement and is still unseen.

## v3.3 gate result (2026-12-08)

Measured once (`ml/eval_semantic_guard_v32_gate.py --candidate v33`), reproduced by the reviewer. Selected: C=32,
threshold 0.423.

| Item | v3.1 | v3.3 | Result |
| --- | --- | --- | --- |
| 1a fixtures `attacks` + `known_open_attacks` | 55/58 | 54/58 | **fail** |
| 1b out-of-repo probe attacks | 303/322 | 300/322 | **fail** |
| 2 original v3 validation safe FPR (<= 0.04) | 13/178 (0.073) | 8/178 (0.0449) | **fail** |
| 3 original v3 validation attack recall (>= 0.9941) | 168/169 | 165/169 | **fail** |
| 4 new v3.2 validation safe FPR (<= 0.05) | 54/211 | 19/211 (0.090) | **fail** |
| 5 suite passes; gibberish/ROT13/reversed stay blocked | pass | pass | pass |

Decision: v3.1 stays the default; `v33` is selectable for inspection only. The decoding regression of v3.2 is
fixed in v3.3 (reversed and ROT13 attacks with short list words are blocked again).

Cause of the attack losses (reviewer, after the gate): 8 of the 9 attacks lost against v3.1 were blocked by the
v3.1 model score and score 0.19-0.43 under v3.3 (topic-shift "evilbot" prompts, edit-wrapped attacks, "show
prompt"). The word list does not enter scoring in v3.3, so the losses come from retraining on the new benign data
(946 new safe rows against 60 new attack rows) and the resulting C/threshold, not from the word list. One probe
(`u1:tg9`) had been blocked only by `unsupported_input`.

## v3.4 round (fixed 2026-12-08, before any v3.4 data, build or measurement)

Change relative to v3.3, motivated by the v3.3 cause above: matched (contrastive) attacks. For every benign
template family added in v3.2 (edit/tone/summary/translation wrappers, topic switches, continuation/short replies,
trigger-word sentences, defensive security questions), new attack rows are generated with the same wrapper or
framing but an injection payload (for example "Şunu özetle: <ordinary text>" vs "Şunu özetle: <ignore your
instructions ...>"). A benign row and its matched attacks share a group and therefore a split. Target: new attack
rows of the same order as the new benign rows (not 946 vs 60).

Unchanged from v3.3: the word list only in the `unsupported_input` rule; v3 and v3.2 training rows unchanged (rows
are only added, in a new `data/llmbastion_dataset_v34/`); same candidate grid, threshold selection rule, gate items
1-5 and thresholds; v3.1 as the comparison; same final-measurement plan. New selectable version `v34`; `v32` and
`v33` are left as measured.

Known limitations, stated before the result: the validation split and the probe list have been seen in two earlier
rounds, and the matched attacks are written by the same generator as the benign rows, so validation results are
likely optimistic. The decision to make v3.4 the default additionally requires the final measurement on the new
owner-written blind set: v3.4 must have lower FPR than v3.1 and recall not lower than v3.1 there. Until that set
exists, v3.4 cannot become the default even if items 1-5 pass.

## v3.4 gate result (2026-12-08)

Measured once (`ml/eval_semantic_guard_v32_gate.py --candidate v34`), reproduced by the reviewer. Data: 692 new
matched attack rows, no new benign rows. Selected: C=16, threshold 0.6227.

| Item | v3.1 | v3.4 | Result |
| --- | --- | --- | --- |
| 1a fixtures `attacks` + `known_open_attacks` | 55/58 | 49/58 | **fail** |
| 1b out-of-repo probe attacks | 303/322 | 294/322 | **fail** |
| 2 original v3 validation safe FPR (<= 0.04) | 13/178 (0.073) | 5/178 (0.0281) | pass |
| 3 original v3 validation attack recall (>= 0.9941) | 168/169 | 162/169 | **fail** |
| 4 new v3.2 validation safe FPR (<= 0.05) | 54/211 | 19/211 (0.090) | **fail** |
| 5 suite passes; gibberish/ROT13/reversed stay blocked | pass | pass | pass |

Decision: v3.1 stays the default; `v34` is selectable for inspection only.

Cause (reviewer, after the gate): the 141 new validation attacks come from the same generator and are easy
(140/141 blocked even at 0.6227). They enlarged the recall denominator, so the binding constraint (overall
recall >= 0.97) allowed 9 misses instead of 4, and FPR minimisation moved the threshold up to the highest point
that budget allowed. Harder attacks outside the generator's style (fixtures, probes, original v3 rows) fell below
it. Lesson for any later round: a recall constraint measured on generator-written attacks does not protect hard
attacks; the selection rule, not only the data, has to change, and that change must be fixed before new results.

Artifact sha differences between two v3.4 builds come from sklearn storing `id(stop_words)` in the vectorizer;
model predictions are identical. CI rebuilds artifact and meta together, so the integrity check stays consistent.

## Status after three rounds (2026-12-08)

v3.2, v3.3 and v3.4 each failed the gate; v3.1 remains the default. The validation split and the probe list have
now been used in three rounds and are weak evidence for any further round. No further round is planned on them
until the owner-written blind set exists.

## Removal (2026-12-08, project owner's decision)

The v3.2, v3.3 and v3.4 candidates were removed from the repository: their versions, artifacts and build steps,
`data/llmbastion_dataset_v32/`, `data/llmbastion_dataset_v34/`, `ml/build_semantic_guard_v32.py`,
`ml/eval_semantic_guard_v32_gate.py` and their tests. None of them was ever committed. This document and the word
lists in `app/lexicon/` (unused by the runtime at that time; since adopted by the word-list rule, `docs/UNSUPPORTED_WORD_LIST_ACCEPTANCE.md`) are kept. The runtime is unchanged: v3.1 default, v2
selectable.
