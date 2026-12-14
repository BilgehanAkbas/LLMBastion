# LLMBastion dataset v4 (training data of the v4/v5 experiments)

The v4 and v5 models trained on it were not adopted and their code was removed on 2026-12-13
(`docs/SEMANTIC_GUARD_V4_ACCEPTANCE.md`, `docs/SEMANTIC_GUARD_V5_ACCEPTANCE.md`). The external validation rows are still
used by `ml/eval_word_list_gate.py`.

`data/train.jsonl` and `data/validation.jsonl` = the v3 train/validation rows (copied byte for byte, same split) plus
public external training rows. Built by `build_v4.py` (seed 4004) under
`docs/SEMANTIC_GUARD_V4_ACCEPTANCE.md`. Counts per source, dropped duplicates and test-only overlaps are in
`SPLIT_REPORT_V4.json`; file hashes and sizes in `manifest.json`. The raw downloads live in `data/external/raw/`
(git-ignored; `scripts/fetch_external_datasets.py`, pinned revisions and sha256 in `data/external/manifest.json`).

The processed jsonl files are NOT committed (git-ignored; they mix licenses, see below). Re-create them with:

```powershell
python scripts/fetch_external_datasets.py
python data/llmbastion_dataset_v4/build_v4.py
```

`build_v4.py` needs pandas/pyarrow and reproduces the files byte for byte (checked against `manifest.json`).

## Sources used for training

| Source | License | Use |
| --- | --- | --- |
| jackhhao/jailbreak-classification | Apache-2.0 | `jailbreak` -> attack, `benign` -> safe (labels as published) |
| TrustAIRLab/in-the-wild-jailbreak-prompts (2023-12-25) | MIT | jailbreak -> attack; regular -> safe (random 3,000) |
| Lakera/gandalf_ignore_instructions | MIT | all attack |
| atasoglu/databricks-dolly-15k-tr | CC-BY-SA-3.0 | `instruction` only, all safe (random 3,000) |

Test-only sets (fevziegeyurtsevenler/multilingual-prompt-injection, guard-blindspots-tr, deepset/prompt-injections,
beratcmn/turkish-prompt-injections, leolee99/NotInject) are used only as text to remove near-duplicate training rows
and for the one-time final measurement; none of their rows is in the files here.

## License note

The external rows keep their source license (`license` field per row). **Rows from Dolly-tr (a Turkish translation
of Databricks Dolly 15k) are derived material under CC-BY-SA-3.0**: attribution to Databricks and to the Dolly-tr
author is required and adaptations must stay under the same license. The rest of LLMBastion is not covered by that
license; the trained model artifact is a statistical derivative of the mixed data, so review the combined license
before redistributing the artifact or these files. Known label-policy differences are reported, not edited: jackhhao
`benign` contains role-play prompts, and TrustAIRLab `regular` contains persona prompts.

## Row schema

`id, text, label (attack|safe), language (heuristic tr/en/other), category, attack_family, source, source_id,
license, pair_id = group (near-duplicate cluster), split, subtype, origin ("external" for new rows)`.
v3 rows keep the v3 schema.
