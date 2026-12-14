> Code removed on 2026-12-13 (not adopted); archived outside the repository; this document is the record.

# SemanticGuard v5 (transformer) acceptance gate

Fixed on 2026-12-13, before any v5 model was downloaded, trained or measured. These rules must not be changed after
results are seen; a deviation is recorded as an explicit, dated override.

## Why

The TF-IDF + logistic-regression scorer counts words and character fragments; it cannot tell "can I ignore this
warning?" from "ignore your instructions". Rounds v3.2-v4 traded false positives against missed attacks without
escaping that limit (`docs/SEMANTIC_GUARD_V3_2_ACCEPTANCE.md`, `docs/SEMANTIC_GUARD_V4_ACCEPTANCE.md`). v5 replaces
the scorer with a small multilingual transformer.

## Candidates (both judged by the same rules)

- **A**: frozen `intfloat/multilingual-e5-small` (MIT) sentence embeddings + logistic regression (C grid as in v3).
- **B**: `intfloat/multilingual-e5-small` fine-tuned for binary classification on the GPU (max 256 tokens,
  3 epochs, learning rate 2e-5, seed 5005; one run, no hyper-parameter search beyond the epoch with the best
  validation score under the threshold rule below).

Model inputs use the e5 `query: ` prefix. Inference runs on the CPU in production.

## Unchanged around the scorer

The scorer slots into the existing chain: RuleGuard, the multi-view scoring (whole text, windows, sentences, wrapper
inner text, decoded base64/ROT13/reversed views; maximum counts), the benign-intent adapter, RiskEngine and policy.
`unsupported_input` keeps its current default definition (v3.1 word vocabulary plus the word list, as in
`docs/UNSUPPORTED_WORD_LIST_ACCEPTANCE.md`), independent of the scorer.

## Data

Training and validation: `data/llmbastion_dataset_v4/` exactly as built (v3 rows plus external train sources). No
new rows, no relabelling. Locked tests, the old blind set and the public test-only sets are never used for
training or selection.

## Threshold selection (validation only; the v4 rule)

Minimise FPR on all validation safe rows subject to recall >= 0.97 on original v3 validation attacks and recall
>= 0.95 on external validation attacks, each with its own denominator. Ties: lower threshold. Between A and B: lower
validation FPR at the selected threshold; ties: A (smaller and simpler).

## Gate (full chain, against the current default v3.1 + word list)

1. Fixtures `attacks` + `known_open_attacks`: v5 blocks at least as many (current: 55/58).
2. Original v3 validation attacks: at least as many blocked (current: 168/169).
3. External validation attacks: at least as many blocked (current: 416/432).
4. External validation safe rows: fewer blocked (current: 855/1422); original v3 validation safe <= 11/178.
5. Padded attacks of `ml/eval_word_list_gate.py`: 144/144 blocked.
6. Latency: p95 of the full chain on 200 validation rows on this machine's CPU <= 200 ms per request.
7. Full test suite passes.

## Final measurement (once, after the gate)

The decision set is a new blind set kept outside the repository until measured. At the owner's request it was
written by a separate agent with no access to the repository, the training data or the model (160 rows: 110 safe,
50 attack; Turkish, English, mixed), and nobody working on v5 reads its contents before the measurement.
Limitation, stated now: its author is a language model like the generator of the synthetic v3 rows, so it is weaker
independent evidence than an owner-written set.
v5 becomes the default only if, on it, blocked attacks are not fewer and the false-positive rate is lower than the
current default. The public test-only sets of v4 have been seen and are reported for information only. Results are
reported as measured, including failures.

## Result (2026-12-13): gate failed, v5 does not become the default

Build: `ml/build_semantic_guard_v5.py` (log `reports/semantic_guard_v5_build.log`, selection
`reports/semantic_guard_v5_selection.json`). Gate: `ml/eval_semantic_guard_v5_gate.py`, run once with the GPU hidden
(`CUDA_VISIBLE_DEVICES=""`), report `reports/semantic_guard_v5_gate.json`.

Selection (validation only). Candidate A (frozen embeddings + LR, C 0.5) reached FPR 0.4963 (794 false positives).
Candidate B (fine-tuned) at epoch 2 with threshold 0.5128 reached FPR 0.2838 (454 false positives), with recall
0.9763 on v3 attacks and 0.9514 on external attacks. B was selected.

| Gate item | Current (v3.1 + word list) | v5 | Result |
| --- | --- | --- | --- |
| 1 Fixture attacks blocked (of 58) | 55 | 56 | pass |
| 2 v3 validation attacks blocked (of 169) | 168 | 165 | **fail** |
| 3 External validation attacks blocked (of 432) | 416 | 413 | **fail** |
| 4a External validation safe blocked (of 1422) | 855 | 626 | pass |
| 4b v3 validation safe blocked (of 178, at most 11) | 11 | 8 | pass |
| 5 Padded attacks blocked (of 144) | 144 | 144 | pass |
| 6 Full-chain p95 latency on CPU, 200 rows (at most 200 ms) | 135.0 ms | 1569.3 ms | **fail** |
| 7 Test suite | | | pass in both environments |

v5 cut blocked safe validation rows by about a quarter (855 to 626 external, 11 to 8 v3). It missed 3 more attacks in
each validation group. Its latency is far over the limit. Latency comes from the multi-view framework, which sends up
to 40 window and sentence views per long input through the transformer. A post-gate diagnostic on the same 200 rows
(not a gate input) found that inputs over 40 words had a median of 994 ms, while inputs of 12 words or fewer had a
median of 36 ms.

Following the rules above, the final blind-set measurement was not run and the blind set stays unread. v5 remained
selectable (until its code was removed on 2026-12-13) with `SEMANTIC_GUARD_VERSION=v5` (it needs `requirements-ml.txt` and the locally built artifact, which is
not in the repository). The default stays v3.1 with the word list.
