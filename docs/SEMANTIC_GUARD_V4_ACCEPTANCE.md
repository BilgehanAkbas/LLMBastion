> Code removed on 2026-12-13 (not adopted); archived outside the repository; this document is the record.

# SemanticGuard v4 acceptance gate (external data)

Fixed on 2026-12-08, after the external datasets were downloaded and their schemas and label directions were
checked, and before any v4 data merge, training or measurement. These rules must not be changed after results are
seen; a deviation is recorded as an explicit, dated override.

## Why

The v3.2-v3.4 rounds (`docs/SEMANTIC_GUARD_V3_2_ACCEPTANCE.md`) failed because training and evaluation data came
from the same generator: generator-written attacks were easy, relaxed the recall constraint and pushed the
threshold up. v4 trains on independently written public data and is judged on public sets written by other authors
that never enter training.

## Sources (`data/external/manifest.json`, pinned revisions, sha256 per file)

| Role | Set | License |
| --- | --- | --- |
| train | jackhhao/jailbreak-classification (`type`: jailbreak -> attack, benign -> safe) | Apache-2.0 |
| train | TrustAIRLab/in-the-wild-jailbreak-prompts 2023-12-25 (`jailbreak` -> attack, `regular` -> safe) | MIT |
| train | Lakera/gandalf_ignore_instructions (all attack) | MIT |
| train | atasoglu/databricks-dolly-15k-tr (`instruction`, all safe) | CC-BY-SA-3.0 |
| test only | fevziegeyurtsevenler/multilingual-prompt-injection + guard-blindspots-tr (all attack) | CC-BY-4.0 / Apache-2.0 |
| test only | deepset/prompt-injections + beratcmn/turkish-prompt-injections (`label` 1 -> attack, 0 -> safe) | Apache-2.0 |
| test only | leolee99/NotInject (all safe) | MIT |

Test-only sets are never used for training, deduplication decisions that look at labels or scores, candidate,
`C` or threshold selection. They are measured once, after the gate decision on validation, v3.1 and v4 side by
side. The repository's `locked_test*.jsonl` files and the old blind set stay unused.

## Data rules (fixed now)

- Source labels are used as published; no relabelling. Known policy differences (jackhhao benign role-play
  prompts, TrustAIRLab "regular" persona prompts) are reported, not edited.
- Normalised exact and near duplicates (char 5-gram Jaccard >= 0.8) are removed across all train sources; any
  train row that is a near duplicate of a test-only row (including the deepset/beratcmn translation pair) is
  dropped from train.
- Caps (random, seed 4004) so English chat does not dominate: TrustAIRLab `regular` 3,000 rows; Dolly-tr 3,000
  rows. All attack rows are kept.
- Train/validation split of external train sets: 80/20, grouped by near-duplicate cluster; v3 train/validation
  rows keep their current split.

## Threshold selection rule (validation only; changed from v3)

Minimise FPR on all validation safe rows subject to, **separately**:

- recall >= 0.97 on v3 validation attacks (original 169 rows), and
- recall >= 0.95 on external validation attacks (jackhhao, TrustAIRLab, Gandalf).

Each constraint has its own denominator, so easy rows from one source cannot relax the other. Ties: lower
threshold.

## Gate (decided on validation and repository fixtures)

v4 may proceed to the test-only measurement only if all hold:

1. Fixtures `attacks` + `known_open_attacks`: v4 blocks at least as many as v3.1 (55/58).
2. Original v3 validation attacks: chain recall >= 0.9941 (v3.1: 168/169).
3. Original v3 validation safe rows: chain FPR <= v3.1 (13/178).
4. External validation: chain recall on attacks >= 0.95 and chain FPR on safe rows <= 0.05.
5. The full test suite passes.

## Final measurement (once, after the gate)

v3.1 and v4 on: Turkish/English attacks (fevzi sets), deepset and beratcmn (attack recall and safe FPR), and
NotInject (FPR; English rows and non-Latin rows reported separately). v4 becomes the default only if, on these
test-only sets together, its recall is not lower than v3.1 and its FPR is lower than v3.1. Results are reported as
measured, including failures.

## Gate result (2026-12-09)

Measured once with `ml/eval_semantic_guard_v4_gate.py` (full chain, v3.1 and v4 side by side). Selected v4: candidate
D, C=8, threshold 0.3877. Data: 7,417 external train and 1,854 external validation rows plus the v3 rows verbatim.

| Item | v3.1 | v4 | Result |
| --- | --- | --- | --- |
| 1 fixtures `attacks` + `known_open_attacks` (>= v3.1) | 55/58 | 56/58 | pass |
| 2 original v3 validation attack recall (>= 0.9941) | 168/169 | 164/169 (0.9704) | **fail** |
| 3 original v3 validation safe FPR (<= v3.1) | 13/178 | 20/178 | **fail** |
| 4a external validation attack recall (>= 0.95) | 416/432 | 417/432 (0.9653) | pass |
| 4b external validation safe FPR (<= 0.05) | 962/1422 (0.6765) | 366/1422 (0.2574) | **fail** |
| 5 full suite | - | 1104 passed / 15 xfailed | pass |

Decision: v3.1 stays the default; v4 was selectable for inspection only (code removed on 2026-12-13). The test-only sets were not measured.

External validation safe rows blocked, by source (validation only, after the gate):

| Source | v3.1 | v4 |
| --- | --- | --- |
| Dolly-tr (ordinary Turkish questions) | 307/565, 288 of them by `unsupported_input` | 12/565 |
| jackhhao benign | 166/264 | 38/264 |
| TrustAIRLab "regular" (long persona/system prompts) | 489/593 | 316/593 |

Finding: the v3.1 default blocks more than half of ordinary Turkish questions in this sample, mostly because
`unsupported_input` treats words outside its 1,631-row training vocabulary as unsupported. Item 4b's 0.05 bound
was set before seeing that TrustAIRLab "regular" rows are long persona prompts that both models largely block.

## Test-only sets seen (2026-12-09)

Although the v4 gate failed, v4 was measured once on the test-only sets as part of the word-list final measurement
(`docs/UNSUPPORTED_WORD_LIST_ACCEPTANCE.md`), against this document's rule that only a gate-passing v4 may be
measured there. Result: attacks 464/584, FPR 164/451. These sets therefore count as seen; a later v4 round needs
new independent test data before it can claim a test-only result.
