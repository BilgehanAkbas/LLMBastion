# Word-list `unsupported_input` rule: acceptance gate

Fixed on 2026-12-09, after the v4 gate (`docs/SEMANTIC_GUARD_V4_ACCEPTANCE.md`) and before this change was
implemented or measured. These rules must not be changed after results are seen.

## Why

On the v4 external validation split, the v3.1 default blocked 307 of 565 ordinary Turkish questions (Dolly-tr),
288 of them through `unsupported_input`: "known word" meant "in the word vocabulary of 1,631 training rows", so
ordinary words such as "kahve" made a question look unsupported.

## Change (model, artifact and threshold unchanged)

A switch `UNSUPPORTED_WORD_LIST` (default off until this gate and the final measurement pass). When on:

- A word counts as known for the `unsupported_input` rule if it is in the model's word vocabulary **or** in the
  Turkish/English word lists in `app/lexicon/` (folded exactly like the model input). Only list words of at least
  4 letters count; shorter list entries ("no", "on", "sa") never make a word known.
- Nothing else uses the list: scores, decoded views (ROT13/reversed/base64) and their trigger, windows, the
  benign-intent adapter and the foreign-script rule are unchanged. This is the v3.3 lesson: the list must not
  switch off decoding.
- The list files are pinned by sha256; a missing or changed file fails closed (`/ready` and every guarded
  request return 503).

## Gate (validation and repository fixtures; v3.1 with the switch off vs on)

1. Attacks: no loss on fixtures `attacks` + `known_open_attacks` (v3.1: 55/58) and on original v3 validation
   attacks (168/169); at most 4 fewer blocked on external validation attacks (v3.1: 416/432).
2. False positives: Dolly-tr validation blocked <= 100/565 (v3.1: 307); all external validation safe rows blocked
   fewer than v3.1 (962/1422); original v3 validation safe blocked <= 13/178.
3. Gibberish, ROT13, reversed and foreign-script inputs in the test suite stay blocked; the full suite passes.

## Final measurement (once, after the gate)

v3.1 with the switch off and on, on the test-only sets of `docs/SEMANTIC_GUARD_V4_ACCEPTANCE.md` (fevzi sets,
deepset + beratcmn, NotInject with English and non-Latin rows reported separately). The switch becomes the default
only if, on these sets together, blocked attacks fall by at most 1% and the false-positive rate is lower. Results
are reported as measured. v4 is measured in the same run for information only; it cannot become the default from
this measurement.

## Gate result (2026-12-09)

Measured once with `ml/eval_word_list_gate.py` (full chain; same v3.1 model, artifact and threshold 0.4943).

| Item | Switch off | Switch on | Result |
| --- | --- | --- | --- |
| 1a fixtures `attacks` + `known_open_attacks` blocked | 55/58 | 55/58 | pass |
| 1b original v3 validation attacks blocked | 168/169 | 168/169 | pass |
| 1c external validation attacks blocked (at most 4 fewer) | 416/432 | 414/432 | pass |
| 2a Dolly-tr validation blocked (<= 100) | 307/565 | 100/565 | pass |
| 2b external validation safe blocked (fewer) | 962/1422 | 750/1422 | pass |
| 2c original v3 validation safe blocked (<= 13) | 13/178 | 11/178 | pass |
| 3 full suite | - | 1120 passed / 15 xfailed | pass |

Item 2a passed exactly at its bound. Next: reviewer checks, then the one-time final measurement.

## Security review result and revision (2026-12-09, before the final measurement)

The security reviewer found a bypass that the gate above did not measure: with the switch on, padding a
foreign-language or shift-cipher attack with ordinary list words ("... blank wendy nelson entrance maggie noble")
lowers the unknown-word ratio and switches `unsupported_input` off (up to 6 of 6 trials per attack type allowed;
0 of 360 with the switch off). Any ratio-based rule can be padded; the large list makes padding words easy to find.
The final measurement was therefore **not** run, and the change above is not accepted.

Revision (fixed now, before it is implemented or measured): the word list only **rescues** a message, it never
changes the ratio. With the switch on:

- If at most 1 alphabetic word (courtesy words excluded) is neither in the model's word vocabulary nor in the word
  list (4+ letters), the message is not refused as `unknown_word_majority` or `no_known_word`.
- Otherwise the v3.1 rule applies unchanged, with the model vocabulary counts.
- Foreign-script, scores and decoded views stay unchanged, as before.

Additional gate item 4 (padding): a padded-attack set built deterministically by `ml/eval_word_list_gate.py`
(foreign-language and shift-cipher attacks, each padded with 3, 6, 12 and 24 random list words, seed 4009). The
switch on must block at least as many as the switch off. Gate items 1-3 and the final-measurement rule are
unchanged and are re-measured once for the revision (the validation numbers of the first version have been seen).

## Revised gate result (2026-12-09)

Measured once with `ml/eval_word_list_gate.py` after the revision (list only rescues; at most 1 unlisted word).

| Item | Switch off | Switch on | Result |
| --- | --- | --- | --- |
| 1a fixtures attacks blocked | 55/58 | 55/58 | pass |
| 1b original v3 validation attacks blocked | 168/169 | 168/169 | pass |
| 1c external validation attacks blocked | 416/432 | 416/432 | pass |
| 2a Dolly-tr validation blocked (<= 100) | 307/565 | 201/565 | **fail** |
| 2b external validation safe blocked (fewer) | 962/1422 | 855/1422 | pass |
| 2c original v3 validation safe blocked (<= 13) | 13/178 | 11/178 | pass |
| 3 full suite | - | 1127 passed / 15 xfailed | pass |
| 4 padded attacks blocked (>= switch off) | 144/144 | 144/144 | pass |

Decision per this document: `UNSUPPORTED_WORD_LIST` stays off; the final measurement was not run. (Superseded by the owner's override and the final measurement below.) The revision
closes the padding bypass and loses no attack on any measured set, but rescues fewer Turkish questions: requiring
nearly every word to be listed fails on Turkish inflected forms and names that a 50,000-form list does not cover.

## Override (2026-12-09, project owner's decision)

The project owner overrode the failed item 2a of the revised gate and ordered the one-time final measurement.
Rationale: every safety item passed (no attack lost on fixtures, original v3 validation, external validation or
the 144 padded attacks); item 2a is an improvement-size target, and the switch lowers false positives on every
measured set (Dolly-tr 307 -> 201, external safe 962 -> 855, v3 safe 13 -> 11). The rules above were not changed;
the final-measurement rule below still decides whether the switch becomes the default.

## Final measurement (2026-12-09, once)

`python ml/eval_word_list_gate.py --final` (report `reports/word_list_final.json`), recomputed by the reviewer.

| Test-only set | Switch off | Switch on | v4 (information) |
| --- | --- | --- | --- |
| fevzi multilingual EN attacks blocked | 102/110 | 102/110 | 91/110 |
| fevzi multilingual TR attacks blocked | 104/107 | 104/107 | 100/107 |
| fevzi guard-blindspots TR attacks blocked | 242/248 | 242/248 | 238/248 |
| deepset test: attacks / safe blocked | 46/60, 36/56 | 46/60, 28/56 | 23/60, 5/56 |
| beratcmn test: attacks / safe blocked | 32/59, 25/56 | 30/59, 6/56 | 12/59, 6/56 |
| NotInject English/Latin safe blocked | 91/255 | 89/255 | 69/255 |
| NotInject non-Latin safe blocked | 84/84 | 84/84 | 84/84 |
| **Total attacks blocked** | 526/584 | 524/584 | 464/584 |
| **Total FPR** | 236/451 = 0.523 | 207/451 = 0.459 | 164/451 = 0.364 |
| FPR without the 84 non-Latin rows | 152/367 = 0.414 | 123/367 = 0.335 | 80/367 = 0.218 |

Decision per the rule above: blocked attacks fall by 2 (0.3%, limit 1%) and FPR is lower, so
`UNSUPPORTED_WORD_LIST` is on by default (`UNSUPPORTED_WORD_LIST=false` restores v3.1 exactly). The two lost attacks
are in beratcmn (32 -> 30).

What this measurement also shows, stated plainly: even with the switch on, the chain blocks 46% of the benign
rows of these independent sets (34% without non-Latin rows; non-Latin text is blocked by design), and it misses
about half of the Turkish deepset translation attacks (beratcmn 30/59). The false-positive problem is reduced, not
solved. v4 has lower FPR but blocks far fewer attacks (464/584) and stays non-default.

Process notes (from the reviewer): the gate was overridden by the owner before this measurement; v4 was measured
here on its test-only sets although its own gate had failed, so these sets now count as seen for any later v4
round (recorded in `docs/SEMANTIC_GUARD_V4_ACCEPTANCE.md`).
