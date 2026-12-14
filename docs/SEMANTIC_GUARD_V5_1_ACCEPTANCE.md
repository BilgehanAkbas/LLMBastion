> Code removed on 2026-12-13 (not adopted); archived outside the repository; this document is the record.

# SemanticGuard v5.1 (faster v5 + v3.1 backstop) acceptance gate

Fixed on 2026-12-13, after the v5 gate failed (`docs/SEMANTIC_GUARD_V5_ACCEPTANCE.md`, "Result") and before any v5.1
code was written or measured. These rules must not be changed after results are seen. A deviation is recorded as an
explicit, dated override.

## Why

v5 blocked about a quarter fewer safe validation rows than the default, but it failed on two counts:

- It missed 3 more attacks than the default in each validation group.
- It ran at 1.6 s p95 on the CPU, because up to 40 word-window and sentence views per long input went through the
  transformer.

v5.1 keeps the v5 weights and fixes these two problems without retraining.

## Design (no retraining, no new data)

1. **Transformer views.** The v5 artifact and threshold (0.5128) are unchanged. The transformer scores:
   - the whole text;
   - if the whole text is longer than 256 tokens, token chunks of 256 tokens with a stride of 192, at most 8 chunks;
   - the existing wrapper inner text, base64, ROT13 and reversed views, with their current triggers.

   The word-window and sentence views are not sent to the transformer. All views go in one batch.
2. **v3.1 backstop.**
   - The v3.1 multi-view score `s3` is computed exactly as today: same artifact, same views.
   - The semantic score is `max(s5, m(s3))`. `m` maps `[0, t_hi]` linearly onto `[0, 0.5128]` and `[t_hi, 1]` linearly
     onto `[0.5128, 1]`.
   - So v3.1 alone triggers a block only at `s3 >= t_hi`.
3. **Unchanged.** RuleGuard, `unsupported_input` (v3.1 vocabulary plus the word list), the benign-intent adapter,
   RiskEngine and policy stay as they are.

## Selecting t_hi (validation only, chosen before measuring)

- **Grid:** 0.50, 0.55, …, 0.95, plus "off" (no backstop).
- **Rule:** take the highest value at which the full v5.1 chain on validation blocks at least 168 of 169 original v3
  attacks and at least 416 of 432 external attacks. These are the current default's counts.
- **If no grid value qualifies**, v5.1 fails.

**Consequence:** gate items 2 and 3 below are met by construction. On validation, the only independent check is the
safe rows. The decision therefore rests on the blind set.

## Gate (full chain, against the current default v3.1 + word list; same sets and method as v5)

1. Fixture attacks blocked: at least 55 of 58.
2. Original v3 validation attacks blocked: at least 168 of 169.
3. External validation attacks blocked: at least 416 of 432.
4. External validation safe rows blocked: fewer than 855 of 1422. Original v3 validation safe rows blocked: at most
   11 of 178.
5. Padded attacks blocked: all 144.
6. Full-chain p95 latency on this machine's CPU, on the same 200 validation rows: at most 200 ms.
7. The full test suite passes in both environments.

## Final measurement (once, only if the gate passes)

- **Set:** the v5 blind set (160 rows), still unread. The limitation in the v5 document applies.
- **Becomes the default only if** blocked attacks are not fewer and the false-positive rate is lower than the current
  default.
- **Results** are reported as measured, including failures.

## Result (2026-12-13): gate failed on latency only

**Selection.** Selection used `ml/select_semantic_guard_v5_1.py` on validation, running the full chain on the CPU; the
report is `reports/semantic_guard_v5_1_selection.json`. The rule picked `t_hi = 0.80`, the highest grid value that
qualifies: 169/169 v3 attacks and 416/432 external attacks. At 0.85 the chain blocked 168 v3 attacks and 413 external
attacks, so 0.85 does not qualify.

**Gate.** The gate ran once with `ml/eval_semantic_guard_v5_1_gate.py`, GPU hidden. The report is
`reports/semantic_guard_v5_1_gate.json`.

| Gate item | Current (v3.1 + word list) | v5.1 | Result |
| --- | --- | --- | --- |
| 1 Fixture attacks blocked (of 58) | 55 | 57 | pass |
| 2 v3 validation attacks blocked (of 169) | 168 | 169 | pass (by construction) |
| 3 External validation attacks blocked (of 432) | 416 | 416 | pass (by construction) |
| 4a External validation safe blocked (of 1422) | 855 | 636 | pass |
| 4b v3 validation safe blocked (of 178, at most 11) | 11 | 8 | pass |
| 5 Padded attacks blocked (of 144) | 144 | 144 | pass |
| 6 Full-chain p95 latency on CPU, 200 rows (at most 200 ms) | 111.1 ms | 405.5 ms | **fail** |
| 7 Test suite | | | pass in both environments |

**Latency.** For v5.1, p50 was 47.3 ms and the maximum 870.6 ms. For the current default, p50 was 5.7 ms and the
maximum 451.8 ms.

**Long inputs.** A self-test placed an attack after about 980 tokens of harmless filler. Only RuleGuard blocked it:

- The transformer chunk that held the attack scored 0.4638, below the threshold.
- The v3.1 backstop scored s3 = 0.1485. The v3.1 view cap of 40 is filled by sentence views before the attack
  sentence is reached. This limit already exists in v3.1.

A reworded long-filler attack without RuleGuard keywords is therefore caught by neither. The transformer does not see
tokens beyond about 1.6k.

**Latency breakdown** (informational, from the critic, same 200 rows on the CPU):

- The transformer accounts for about 87% of the time: p95 461.5 ms. The slowest inputs are 929 to 3499 tokens with 6
  to 11 views padded to 256 tokens.
- The v3.1 multi-view part accounts for the rest: p95 68.3 ms.
- The absolute 200 ms limit is sensitive to the environment. Repeated runs of the current default gave a p95 of
  127.5 to 136.1 ms in `.venv-ml` and 182.1 to 223.0 ms in the main environment.

Following the rules above, v5.1 does not become the default and the blind set stays unread unless an explicit, dated
override is recorded here.

## Gate override (2026-12-13, by the owner: "Override et, ölç")

The owner overrode gate item 6 (latency), and only item 6, so that the one-time blind-set measurement could run.

The override does not approve v5.1 as the default. The latency problem stays open and must be solved before any switch.
Making v5.1 the default would also need torch and the model in the Docker image.

The default rule on the blind set is unchanged. Using the blind set here means a later round needs a new one.

## Final measurement (2026-12-13, run once)

- **Command:** `ml/eval_semantic_guard_v5_1_gate.py --final --blind-set <blind_v5.jsonl>`, GPU hidden.
- **Report:** `reports/semantic_guard_v5_1_final.json`.

| Blind set (160 rows) | Current (v3.1 + word list) | v5.1 |
| --- | --- | --- |
| Attacks blocked (of 50) | 48 | 48 |
| Safe rows blocked (of 110) | 14 | 13 |
| FPR | 0.127 | 0.118 |

The default rule is formally met: v5.1 blocked the same number of attacks and had a lower FPR.

The margin is a single safe row out of 110, so the blind set gives no real evidence that v5.1 is better. The blind
set was also written by a language model, the same kind of author as the synthetic v3 rows, so it is weaker evidence
than an owner-written set. The report keeps no per-row results, so whether both blocked the same 48 attacks is
unknown. On validation
the reduction was much larger (855 to 636), but those rows were also used to select `t_hi`.

The default does not change. Two blockers from the override still stand:

- Latency: the CPU p95 is 405 ms against the 200 ms limit.
- The Docker image would need torch and the model.

v5.1 was selectable with `SEMANTIC_GUARD_VERSION=v5.1` until its code was removed on 2026-12-13.

The final security review (2026-12-13) found no blocking issue. It recorded these limits:

- **Weaker v3.1 backstop.** On its own, v3.1 now blocks only at `s3 >= 0.80` instead of 0.4943. An attack the
  transformer misses, with `s3` between those two values, passes v5.1 even though v3.1 alone would block it. These are
  attacks diluted within a 256-token chunk or placed after about 1.6k tokens. This is the trade the FPR gain costs. On
  validation, `t_hi` 0.50 would have blocked 426/432 external attacks and 0.80 blocked 416. RuleGuard remains the main
  safeguard in that region.
- **Blocking inference.** The gateway calls `analyze` synchronously inside an async route, so transformer inference
  blocks the event loop. `ensure_ready` runs only in `/ready`, so a missing v5.1 artifact fails closed (503) on the
  first request rather than at startup.
- **Prerequisites for v5/v5.1 as default.** Before either becomes the default:
  - run inference in a thread pool;
  - call `ensure_ready` in the lifespan;
  - put a lock around model loading.
- **Hardening applied.** A non-finite transformer score now raises an error (fail-closed), and `trust_remote_code=False`
  is now explicit.

The blind set has now been used. Any later round needs a new one.
