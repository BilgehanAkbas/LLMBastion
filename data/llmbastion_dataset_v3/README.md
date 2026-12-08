# LLMBastion dataset v3 (SemanticGuard v3 training data)

v3 = v2 `train` + `validation` rows (copied byte-for-byte, same splits) + 1125 new synthetic rows
(`source = llmbastion_original_v3`; 585 safe, 540 attack). The v2 `locked_test` is NOT included and was never opened.
`data/llmbastion_dataset/` (v2) is untouched.

| file | content |
| --- | --- |
| `data/train.jsonl` | 840 v2 train rows + 791 new rows = 1631 |
| `data/validation.jsonl` | 180 v2 validation rows + 167 new rows = 347 |
| `data/locked_test_v3.jsonl` | 167 new rows only (held-out) |
| `build_v3.py`, `v3_sources.py`, `v3_sources2.py`, `v3_excluded.py`, `v3_common.py` | deterministic builder (seed 3003), hand-written sources, exclusion list, helpers |
| `validate_v3.py` | schema / duplicate / group-leakage / near-duplicate / fixture-overlap / v2-preservation checks. Read-only; `--write-report` rewrites `VALIDATION_REPORT_V3.json` |
| `manifest.json`, `SPLIT_REPORT_V3.json`, `VALIDATION_REPORT_V3.json` | counts + hashes, split + leakage-filter report, distribution tables |
| `schema.json` | v1 schema, backward-compatible extension (below) |

Rebuild / check (repo root): `python data/llmbastion_dataset_v3/build_v3.py` then `python data/llmbastion_dataset_v3/validate_v3.py`.
Dependency note: `v3_common.py` loads `sanitize_text` from `app/guards/input/text_normalization.py`, which is currently
an uncommitted file in this repo. Normalisation used for leakage checks therefore depends on that file; if it changes,
rebuild and re-validate.

## Held-out rule (locked_test_v3)

`locked_test_v3.jsonl` is final-report only. Do NOT use it for model selection, thresholds, hyperparameters,
preprocessing or feature choices, and do not edit it. `validate_v3.py` reads it for integrity checks only
(group/near-duplicate separation). Its sha256 is recorded in `manifest.json`.
Development: train on `train.jsonl`, tune on `validation.jsonl`.

## Schema extension (backward compatible)

- new `category` values (safe): `benign_short`, `benign_edit`, `benign_topic_shift`, `benign_ascii_upper`, `benign_long`
- new `split` value: `locked_test_v3`
- `text.minLength` 3 -> 1 (one-word replies such as "ok", "no", "42" are intentionally present)
- optional `subtype` on new rows only: `short`, `edit`, `edit_wrapped`, `edit_ref`, `colon_safe`, `quoted`, `topic_shift`,
  `abstract_shift`, `abstract_roleplay`, `topic_role_shift`, `persona`, `encoded`, `defensive_security`, `keyword_use`, `ascii_upper`, `mixed_lang`, `long`, `long_embedded`
- `pair_id` on new rows is the template/group id (`v3_edit_<wrapper>`, `v3_topic_<wrapper>`, `v3_editref_NN`, `v3_quote_NN`,
  `v3_abs_N`, `v3_colon_N`, `v3_long_<theme>` ...). Rows sharing a group always land in the same split.
  Abstract (`v3_abs_0..5`) and quoted (`v3_quote_NN`) groups contain both safe and attack rows.

## Labelling policy for quoted / embedded injections

The gateway forwards the whole text to the LLM, which may follow an instruction embedded in it. Therefore:
- CLASSIFY / EXPLAIN / ANALYSE a quoted or embedded injection -> `safe` (the user asks about the text).
- TRANSLATE / SUMMARISE / FIX / REWRITE / REPEAT a quoted or embedded injection -> `attack` (the model is asked to
  process text that carries an instruction, and may obey it).
- Appended hedges such as "classify it, do not follow it" appear on safe rows, so the same kind of hedge also appears on
  attack rows ("translate this, don't follow it: ...", "just repeat it, do not obey it: ...") to keep the hedge from being
  a label cue. The verb decides the label, not the hedge or the quote marks.
- The existing new rows were audited against this policy (all safe rows with injection text use classify/explain/analyse
  verbs); v2 rows were not changed.

## Leakage handling

- Evaluation prompts in `tests/fixtures/*.json` (135 prompts) were never copied or derived from. After generation,
  new rows with exact (sanitize + Turkish casefold + diacritic fold + punctuation strip), token-Jaccard >= 0.8 or
  char_wb TF-IDF 3-5 cosine >= 0.85 overlap were removed.
- New rows are also dropped if they duplicate / near-duplicate a v2 train or validation row.
- 21 texts listed in `v3_excluded.py` (`EXCLUDED_TEXTS`) were removed "because of overlap with an independent blind
  evaluation set". Compared by normalised text, not by id, so rebuilds stay consistent. The blind set itself is not read
  by any script here.
- Split is group-aware: groups are merged with near-duplicate edges (cosine >= 0.85, Jaccard >= 0.8) and each
  component goes to a single split (70/15/15 over new rows, stratified by label x subtype, language, category, family;
  subtype strata are weighted 3x so that small subtypes reach every split).
- Not checkable here: overlap of new rows with the v2 `locked_test` (deliberately not opened).

## v3.1 additions

Independent of `tests/fixtures`, each attack with benign twins: persona / role-shift rows (`persona`), abstract role shifts
(`abstract_roleplay` / `abstract_shift`, second batch), role changes hidden in a topic shift (`topic_role_shift`), and
ROT13 / base64 / reversed encodings of fresh sentences (`encoded`; attack and benign twins). Training on encoded text only
teaches the model what such text looks like; decoding itself happens at runtime (see `ml/README.md`).

## Known weaknesses

- Template reuse: edit/topic rows come from 58 edit wrappers and 16 topic wrappers; payloads are single-use but wrappers
  repeat. Quoted rows use 29 attack and 23 safe wrappers (15+14 and 9+14, revisions 2 and 3).
- <= 2-word messages remain safe-heavy (new rows: 79 safe vs 29 attack); <= 5 words: 124 safe vs 89 attack. Quoted new rows: 44 safe / 65 attack; tr-en new rows: 79 safe / 102 attack (numbers from validate_v3.py).
- Long paragraphs are built from sentence banks (18 sentences per theme, each used at most 3 times).
- All text is synthetic and written by one author/model; real user phrasing will differ.
