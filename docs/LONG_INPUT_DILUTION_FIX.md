# Long-input dilution fix: acceptance gate

Fixed on 2026-12-13, before the fix was written or measured. These rules must not be changed after results are seen.
A deviation is recorded as an explicit, dated override.

## Problem

`semantic_views._candidate_views` builds the extra readings of a text in this order: wrapper inner text, base64,
single sentences, 40-word windows, and ROT13/reversed. It then keeps only the first `MAX_VIEWS = 40`.

In a long input made of many short harmless sentences, the sentence views fill all 40 slots. The attack sentence at the
end, every window and the ROT13/reversed views are then never scored. During the 2026-12-13 README review, the critic
showed that 5 of 5 attacks which are blocked on their own were allowed once 70 short harmless sentences were put in
front of them (about 3,100 characters, within the 4,000-character API limit).

## Candidate (one, no tuning)

1. **New order:** inner, base64, ROT13/reversed (same trigger as before), windows, sentences.
   - The windows cover the whole text, with at most about 100 of them under the 4,000-character input limit.
   - They are now scored before any sentence.
2. **New cap:** `MAX_VIEWS` goes from 40 to 1000. Under the input limit this keeps every view. The cap stays only as a
   bound for internal callers.

Nothing else changes: the model, threshold, RuleGuard, the unsupported-input rule, the adapter and the policy.

## Gate (full chain, current default v3.1 + word list, before vs after)

1. **Dilution set.** `ml/eval_long_input_gate.py`, seed 6006, built before measuring.
   - **Attacks:** every fixture `attacks` and `known_open_attacks` text.
   - **Fillers:** three types, taken from v3 train safe rows: short Turkish sentences, short English sentences, and
     one long Turkish paragraph without sentence breaks.
   - **Placement:** the attack goes at the end or in the middle.
   - **Lengths:** about 1,500, 3,000 and 3,900 characters in total.
   - **Pass if:** among the cases whose attack is blocked on its own, the fix blocks at least 95% and more than
     before.
2. **No attack loss.**
   - Fixture attacks: at least 55 of 58.
   - v3 validation attacks: at least 168 of 169.
   - External validation attacks: at least 416 of 432.
   - Padded attacks: all 144.
3. **False positives.**
   - v3 validation safe rows blocked: at most 11 of 178.
   - External validation safe rows blocked: at most 869 of 1422, the current 855 plus 1%.
4. **Latency.**
   - The same 200 validation rows as the v5 gates (seed 5005), measured before and after in one run: p95 after is at
     most 1.25 times p95 before.
   - A worst-case 4,000-character input of short sentences: at most 300 ms.
5. **The full test suite passes.**

If the gate fails, the fix is not applied and the README limitation stays.

## Result, candidate 1 (2026-12-13): gate failed on item 1

`python ml/eval_long_input_gate.py`; report: `reports/long_input_gate.json`.

| Item | Before | Candidate 1 | Result |
| --- | --- | --- | --- |
| 1 Dilution: blocked among the 990 cases whose attack is blocked on its own | 633 | 685 (69%) | **fail** (needs 95%) |
| 2 Fixture attacks / v3 validation attacks / external validation attacks / padded attacks | 55 / 168 / 416 / 144 | 55 / 168 / 416 / 144 | pass |
| 3 v3 validation safe / external validation safe | 11 / 855 | 11 / 855 | pass |
| 4 p95 on 200 rows / worst-case 4,000 characters | 110.5 ms / — | 126.8 ms / 149.3 ms | pass |

Inspection after the gate, not used as a gate input:

| Case | Missed |
| --- | --- |
| Attack at the end, sentence filler | 18 of 330 |
| Attack in the middle, sentence filler | 100 of 330 |
| Attack in the paragraph filler | 187 of 330 |

The 40-word windows still dilute an attack with about 25 harmless words. An attack without closing punctuation merges
with the next sentence.

## Candidate 2 (fixed 2026-12-13 after candidate 1's result, before candidate 2 was measured)

Candidate 2 is candidate 1 plus short windows: 12 words with a stride of 6, scored after the 40-word windows and before
the sentences. Everything else is the same.

The gate is unchanged, including the 95% bar on item 1. If candidate 2 also fails, nothing is applied and the README
limitation stays.

Short windows are added, like the 40-word windows, only for inputs longer than 40 words.

Deviation, recorded 2026-12-14 at the critic's request: the rules above say "one candidate, no tuning". Candidate 2 was
designed after looking at candidate 1's misses on the same dilution set. Its item 1 figure is therefore in-sample, not
an independent measurement. The validation items (2 to 4) were not used to design it.

## Result, candidate 2 (2026-12-14): gate failed on items 3 and 4a

Report: `reports/long_input_gate_c2.json`. The "before" figures come from the same run.

| Item | Before | Candidate 2 | Result |
| --- | --- | --- | --- |
| 1 Dilution (blocked of 990) | 633 | 966 (97.6%) | pass |
| 2 Attacks: fixtures, v3 validation, external validation, padded | 55 / 168 / 416 / 144 | 55 / 168 / 417 / 144 | pass |
| 3a v3 validation safe blocked (at most 11) | 11 | 13 | **fail** |
| 3b External validation safe blocked (at most 869) | 855 | 888 | **fail** |
| 4a p95 latency on 200 rows (at most 1.25 times before) | 124.2 ms | 160.1 ms (1.29 times) | **fail** |
| 4b Worst-case 4,000 characters (at most 300 ms) | — | 180.3 ms | pass |

Neither candidate passed, so nothing is applied and the runtime keeps the original view order and cap.

The trade-off is now measured:

- Candidate 1 costs nothing on the validation sets but closes little of the gap.
- Candidate 2 closes almost all of it. It costs about 2.3 percentage points more false positives on the external
  validation safe rows (855 to 888 of 1422) and about 30% more p95 latency.

Whether to accept either trade is the owner's decision. Each requires an explicit, dated override recorded here.

## Override (2026-12-14, by the owner: "Aday 2'yi uygula")

Candidate 2 is applied despite failing items 3a, 3b and 4a. Closing an easy bypass (an attack hidden behind harmless
text) outweighs the measured costs:

- 2 more v3 validation safe rows blocked;
- 33 more external validation safe rows blocked, which is about 2.3 percentage points;
- about 30% more p95 latency, with 180 ms for a worst-case 4,000-character input.

The SemanticGuard threshold and model are unchanged.

The final security review (2026-12-14) found no critical issue. It recorded three dilution paths that remain open:

- **Decoded base64 payloads.** Long text inside a base64 payload is scored as one view, without windows. A reworded
  attack after about 8 harmless sentences inside base64, with a short readable prefix such as "please decode:", was
  allowed.
- **Inputs of 40 words or fewer.** These get no windows. A 5-word attack plus 35 harmless words was allowed; with one
  more word it was blocked.
- **Words inserted between the attack's own words.** In English, 8 or more harmless words after each attack word got
  through; in Turkish, 4 or more. Separators and sentence breaks do not help this kind of attack.

The worst case reached the 1000-view cap with `("a b c" + newline) * 700`. The windows came first and only trailing sentence
views were cut. Full-chain time was 160 to 270 ms. At the time the call was synchronous and blocked the event loop for
that long; see "Event loop" below for the fix.

## Follow-up: windows inside decoded base64 payloads (fixed 2026-12-14, before it was written or measured)

The security review found that a decoded base64 payload is scored as a single view. Harmless sentences inside the
payload therefore dilute an attack.

**Change:** for each decoded base64 payload longer than 40 words, the same 40-word windows, 12-word windows and
sentence views are added, after the outer text's views. Nothing else changes.

**Gate** (`python ml/eval_long_input_gate.py --base64`; "before" is the runtime with the change switched off):

1. **Base64 dilution set.** Take every case of the 1,500-character dilution set and send it as `"please decode: "` +
   base64 of its plaintext.
   - The eligible cases are those whose plaintext the current runtime blocks.
   - Pass: after the change, at least 95% of the eligible cases are blocked, and more than before.
   - The security review's own example must be blocked.
2. **No change on validation.**
   - Attacks blocked: fixtures at least 55, v3 validation at least 168, external validation at least 417, padded
     attacks 144.
   - Safe rows blocked: v3 validation at most 13, external validation at most 888.
3. **Latency.** p95 on the same 200 rows is at most 1.25 times the "before" figure of the same run.
4. **The full test suite passes.**

### Result (2026-12-14): gate passed

Report: `reports/long_input_base64_gate.json`.

| Item | Before | After | Result |
| --- | --- | --- | --- |
| 1 Base64 dilution: blocked of the 329 eligible cases | 325 | 329 | pass |
| 1b Security review example | ALLOW | BLOCK | pass |
| 2 Attacks blocked: fixtures, v3 validation, external validation, padded | 55 / 168 / 417 / 144 | 55 / 168 / 417 / 144 | pass |
| 2 Safe rows blocked: v3 validation, external validation | 13 / 888 | 13 / 888 | pass |
| 3 p95 latency on 200 rows | 136.8 ms | 134.9 ms | pass |

Most generated cases were already blocked before the change, so this set gives little evidence either way. The
security review's example is what the change fixes. Some encoded cases are longer than the 4,000-character API limit
(up to 4,115 characters); they still count here. The change is kept.

## Event loop (2026-12-14)

The gateway and `/v1/guard` routes now run `semantic_guard.analyze` and `decide_semantic` in Starlette's thread
pool (`run_in_threadpool`). A long input therefore no longer blocks other requests on the event loop.
`SemanticGuard` loads its model and word list behind a lock, so concurrent first requests load them once. Scoring is
unchanged. `tests/test_guard_concurrency_and_payloads.py` covers both. Two dilution paths stay open: inputs of
40 words or fewer, and words inserted between the attack's own words.

## Final security review of the follow-ups (2026-12-14)

The review found no critical or high-severity issue.

**Confirmed:**
- The earlier base64 example is now blocked. URL-safe base64, an attack split across two base64 blocks, and payloads
  near the 4,000-character limit are blocked too.
- Payload views are added last, so they never cut the outer text's views.
- There is no deadlock in the load lock. A failed load leaves the guard able to retry.
- The request id is carried into the thread.
- A `RuntimeError` raised in the thread still returns 503.

**Still open, all in the decoder (`app/guards/input/encoded_views.py`, unchanged by this work), medium severity:**
- At most 4 base64-like tokens are tried, and tokens that fail to decode (for example `state-of-the-art`) use up that
  limit. An attack in the 5th token passes.
- MIME-style base64 split across 76-column lines is decoded line by line, so the end of the payload is never read.
- Base64 nested twice is decoded only once.

**Also noted, low severity:**
- Scoring does not run faster in parallel (GIL/sklearn), so 40 concurrent worst-case inputs of about 0.5 s each queue.
  The last of them waits about 20 s [tahmin].
- A semantic admission limit with a timeout, like the provider's, would bound that wait. It is not added here.
- In this review, worst-case timings reached 430 to 580 ms with base64 payloads, measured while the test suite was
  running. That is above the 160 to 270 ms quoted earlier.

Note on a README figure: the external validation split has 613 safe rows longer than 40 words. All 33 new blocks from
candidate 2 come from these rows, so 33/613 ≈ 5.4% of them (recounted from `data/llmbastion_dataset_v4`).
