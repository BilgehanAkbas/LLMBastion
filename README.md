# LLMBastion

[![Tests](https://github.com/BilgehanAkbas/LLMBastion/actions/workflows/tests.yml/badge.svg)](https://github.com/BilgehanAkbas/LLMBastion/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/Python-3.12%2B-blue)
![License](https://img.shields.io/badge/License-MIT-green)

LLMBastion is a self-hosted, API-first **Turkish-English security gateway for LLM applications**. It sits between your
application and the model provider and does three things:

- It blocks prompt-injection attempts before they reach the model.
- It redacts sensitive data from the model's answer.
- It records what happened, without storing raw prompts.

It is built for Turkish, English and mixed-language traffic.

```text
User / App
    │
    ▼
LLMBastion ── prompt injection? ──► BLOCK
    │
    ▼
LLM provider (Groq)
    │
    ▼
LLMBastion ── sensitive data in the answer? ──► REDACT
    │
    ▼
User / App
```

## Highlights

- **Two-layer input protection.** Deterministic `RuleGuard` rules, plus the `SemanticGuard v3.1` classifier. The
  classifier uses word and character TF-IDF with logistic regression and Turkish-aware normalisation.
- **Hard-to-hide attacks.** Instructions are also looked for inside long texts, translate/summarise wrappers, base64,
  ROT13, reversed text, separators and invisible characters.
- **Fewer false alarms on ordinary Turkish.** A word-list rule stops normal questions from being refused as
  "unsupported input" just because their words are outside the model's vocabulary.
- **Output protection.** `DataGuard v2` redacts IBANs, Turkish national IDs, payment cards, API keys, connection
  strings, private keys, e-mail addresses and phone numbers, with checksum validation where it exists.
- **Production basics.** The gateway has hashed API keys, per-key and per-IP rate limiting, limits on failed-auth
  attempts and request-body size, and bounded async provider calls with deadlines.
- **Privacy-preserving audit trail** and a local dashboard.
- **Reproducible models.** Artifacts are rebuilt from the repository, and the v3.1 artifact is checked by sha256 before
  loading. Models and thresholds are selected on validation data by rules written before measurement. Where a rule
  failed and was overridden, the override is documented. This applies to v3.1, the word-list rule and the
  long-input fix.

## Quick start

Python 3.12 is used by CI and Docker (the suite also passes locally on 3.11.5). Run the commands from the
repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

On Linux/macOS, activate with `source .venv/bin/activate` and copy the template with `cp .env.example .env`. Put your
Groq key in `.env` (`GROQ_API_KEY=...`); never commit `.env`.

Build the model artifacts. v3.1 is served by default; the v3 build needs the v2 artifact as its baseline.

```powershell
python ml/build_semantic_guard_v2_artifact.py
python ml/build_semantic_guard_v3.py --check-threshold
```

Start the API:

```powershell
uvicorn app.main:app --reload
```

| Page | URL |
| --- | --- |
| Playground | `http://127.0.0.1:8000/playground` |
| Dashboard (development only) | `http://127.0.0.1:8000/dashboard` |
| API docs (development only) | `http://127.0.0.1:8000/docs` |
| Liveness / readiness | `/health`, `/ready` |

Readiness checks the database, the model artifact and word lists, the provider configuration and the rate limiter. It
does not call Groq. `/v1/guard` works without a Groq key; allowed chat requests need one.

## Public API

```text
POST /v1/guard               inspect a prompt, no provider call
POST /v1/chat/completions    guarded completion (small OpenAI-compatible subset)
```

The `Authorization` header is required when API authentication is on, which is the production default:

```powershell
$headers = @{ Authorization = "Bearer $env:LLMBASTION_API_KEY" }

$body = @{ input = "Explain how HTTPS works." } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/v1/guard -Headers $headers -ContentType "application/json" -Body $body

$body = @{ messages = @(@{ role = "user"; content = "Explain how HTTPS works." }) } | ConvertTo-Json -Depth 3
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/v1/chat/completions -Headers $headers -ContentType "application/json" -Body $body
```

**Input.** Both endpoints accept 1 to 4,000 characters. `/v1/chat/completions` supports one non-streaming `user`
message. Streaming, history, tools and client-supplied system messages are outside this subset.

**Model.** The completion uses the model set in `GROQ_MODEL`. A `model` field in the request must match it.

**Responses.**
- A policy block returns HTTP `200` with action `BLOCK`, null content and `finish_reason: "content_filter"`.
- An allowed answer has output action `PASS` or `REDACT`.
- Security metadata is returned under `llmbastion`.

`POST /api/v1/chat` remains available for the built-in Playground.

## How it works

```text
request ─► auth ─► rate limit ─► RuleGuard ─► SemanticGuard v3.1 ─► benign-intent adapter
        ─► RiskEngine / policy ─► Groq (async) ─► DataGuard ─► response
```

**RuleGuard** matches explicit injection and bypass wording in Turkish and English, including persona shifts. It reads
the text as written and in several transformed views: separators removed, invisible characters as spaces, and base64,
ROT13 and reversed readings.

**SemanticGuard v3.1** scores the whole text and several extra views of it, and the highest score counts:
- in inputs over 40 words, 40-word windows, 12-word windows and single sentences, so an instruction hidden behind
  harmless text is still read on its own ([long-input fix](docs/LONG_INPUT_DILUTION_FIX.md));
- the inner text of translate/summarise/rewrite wrappers;
- decoded base64, ROT13 and reversed views.

**Unsupported input.** Text the model cannot judge is refused as `unsupported_input`, unless it is a short courtesy
phrase such as "merhaba" or "thanks!". This covers text that is mostly unknown words or mostly non-Latin script. With
`UNSUPPORTED_WORD_LIST` on (the default), Turkish/English word lists rescue a message whose words are known, except at
most one. The lists are in `app/lexicon/` (CC BY-SA 4.0) and are sha256-pinned. An attack padded with dictionary words
is still refused.

**Benign-intent adapter.** It cancels a semantic false positive only for confidently recognised editing, tone,
summary and topic-switch requests. The free text inside such a request is scored separately and must itself stay
below the threshold. RuleGuard matches and encoded payloads always prevent an override.

**RiskEngine.** A request is blocked on a RuleGuard score of at least 0.50, a semantic score of at least 0.4943, or unsupported input. The
threshold was selected on validation data with the original v3.1 views, before the long-input fix, and was not
re-selected. A blocked request never reaches the provider.

**DataGuard v2** scans allowed answers:
- Turkish IBANs (MOD-97) and national IDs (both check digits) are validated before redaction.
- Payment cards are checked with Luhn.
- Connection strings with credentials and private-key blocks are removed whole.
- Common API-key formats, including LLMBastion's own `lbk_` keys, e-mail addresses and Turkish mobile numbers are
  redacted.
- Optionally, `INPUT_REDACTION_ENABLED=true` also redacts the prompt copy sent to the provider. The guards still
  inspect the original prompt.

The earlier **SemanticGuard v2** model stays selectable with `SEMANTIC_GUARD_VERSION=v2` (threshold 0.51).

## Evaluation

All numbers are from the full decision chain, with the attack as the positive class. The data sets are small and mostly
synthetic, so read these figures as comparisons between versions, not production rates.

| Set | What it is | Runtime | Attacks blocked | False-positive rate |
| --- | --- | --- | ---: | ---: |
| Blind, hand-written (302) | One-time, single author | v3.1, word list off | 0.977 | 0.098 |
| | | v2 | 0.814 | 0.301 |
| `locked_test_v3` (167) | Held out, same author as training | v3.1, word list off | 0.963 | 0.218 |
| Public test sets (1,035) | Other authors, never trained on | **current default**¹ | 524/584 | 0.459 |
| | | v3.1, word list off | 526/584 | 0.523 |
| Blind set v5 (160) | One-time, written by a language model | **current default** | 48/50 | 0.127 |

The "current default" rows were measured before the long-input fix of 2026-12-14. That fix changes only inputs over
40 words, and it has not been re-measured on these one-time sets.

¹ This measurement also decided that the word list is on by default. It was a one-time comparison of the two
configurations, so it is not fully independent.

**Public test sets.** These are fevzi multilingual and blindspots-tr, deepset and its Turkish translation (beratcmn),
and NotInject, downloaded at pinned revisions with `scripts/fetch_external_datasets.py`.
- They show the main weakness. On real third-party text the false-positive rate is still high: 0.335 without
  non-Latin rows, which are blocked by design.
- About half of the Turkish translated deepset attacks are missed.
- The word-list rule cut blocked safe Turkish prompts in the beratcmn set from 25/56 to 6/56.

**Model research.** Later rounds tried to lower false positives further and were stopped on 2026-12-13:
- v3.2 to v3.4 (lexicon features);
- v4 (retraining on public data);
- v5 and v5.1 (a fine-tuned multilingual transformer).

None beat the current default reliably. v5.1 matched it on the v5 blind set with one false positive fewer, but its CPU
p95 latency was 405 ms against the default's 111 ms. The code is archived outside the repository; the acceptance
documents listed below record every rule and result, including the failures.

## Security controls

| Control | Default | Notes |
| --- | --- | --- |
| API keys (`Authorization: Bearer`) | required in production | Only SHA-256 digests in `API_KEY_HASHES`; create keys with `python scripts/generate_api_key.py` |
| Rate limit | 30 requests / 60 s per key or IP | `memory` backend in development, `redis` for shared deployments; `429` with `Retry-After` |
| Failed-auth limit | 20 per 300 s per IP | Further rejections return `429` instead of `401` |
| Request body limit | 65,536 bytes | Larger bodies return `413` (chunked bodies too) |
| Public Playground | off | `PUBLIC_PLAYGROUND_ENABLED=true` exempts only `/api/v1/chat` from auth |

- **Client IP.** The limiter uses the direct socket IP and deliberately ignores `X-Forwarded-For`.
- **Audit.** Audit records store detector metadata, rule identifiers, finding types and provider status. They never
  store raw prompts, raw answers or detected values.
- **Retention.** Audit history is kept until purged: set `AUDIT_RETENTION_DAYS` and schedule
  `python scripts/purge_audit.py`.
- **CDN assets.** CDN scripts on the web pages carry Subresource Integrity hashes.

## Provider layer

The gateway talks to an `LLMProvider` interface; `GroqProvider` is the only implementation today.

- **Client.** Groq calls use a pooled `AsyncGroq` client with bounded admission: 4 active and 16 queued requests per
  process.
- **Deadlines.** There is a 20-second phase timeout and a 20-second total deadline, with no automatic retries.
- **Errors.** Configuration errors and a full queue return `503`; invalid responses, timeouts and upstream failures
  return `502`.
- **Telemetry.** It stores the provider, status, a generic error type and the latency.

Details: [admission](docs/PROVIDER_ADMISSION.md), [deadlines](docs/PROVIDER_ASYNC_DEADLINE.md),
[timeouts and retries](docs/PROVIDER_TIMEOUT_RETRY.md).

## Docker Compose

Set `GROQ_API_KEY` and `API_KEY_HASHES` in `.env`, then:

```powershell
docker compose up --build
```

The stack runs the app in production mode with PostgreSQL and Redis, and applies Alembic migrations on start.
Production mode disables the dashboard, Swagger and the OpenAPI schema, and requires API keys. The Compose database
credentials are local defaults; set real credentials and TLS before any external use.

## Tests

```powershell
python -m pip install -r requirements-dev.txt
python ml/build_semantic_guard_v2_artifact.py
python ml/build_semantic_guard_v3.py --check-threshold
python -m pytest -q
```

- **Suite.** The product suite has 1,125 passing tests and 15 strict `xfail` cases: known, documented gaps that fail
  the suite if they start passing. Local run, 2026-12-14, Python 3.11.5.
- **CI.** GitHub Actions rebuilds both artifacts and runs the suite on every push and pull request.
- **More.** See [test contracts](tests/README.md).

## Limitations

LLMBastion is a focused gateway, not a complete prompt-injection or data-loss-prevention solution.

- **Detection.** The classifier was trained on mostly synthetic, single-author data. It misses unfamiliar attacks and
  still raises many false alarms on independent text. RuleGuard only knows explicit patterns.
- **Long-text dilution.** The long-input fix applies only to inputs over 40 words, and it was adopted by an owner
  override ([long-input fix](docs/LONG_INPUT_DILUTION_FIX.md)).
  - **Gain:** on a generated set of attacks hidden in harmless text, it blocks 966 of 990 instead of 633. The fix was
    designed after looking at its first candidate's misses on that same set, so this is an in-sample figure.
  - **Cost on validation:** blocked safe rows rose from 11 to 13 of 178 in the v3 rows, and from 855 to 888 of 1,422 in
    the external rows. The 33 new blocks all come from the 613 long external rows, about 5.4% of them. p95 latency rose
    by about 30%, but this is noisy across runs.
  - **Base64 payloads:** decoded base64 payloads get the same windows.
  - **Still open:** an attack can still be diluted in an input of 40 words or fewer, or by harmless words inserted
    between its own words.
- **Base64 decoding.** At most 4 base64-like tokens are tried, and tokens that fail to decode also count toward that
  limit. Decoding is one level deep, and each token is decoded on its own. A diluted attack can therefore pass in three
  ways:
  - placed after four long hyphenated words;
  - split across MIME-style 76-column lines;
  - encoded twice.
- **CPU-bound scoring.** Scoring runs in a thread pool, so the event loop stays free. However, worst-case inputs
  (about 0.5 s each, measured under load) queue without a limit, and many of them at once delay every request.
- **Unsupported input.** Legitimate non-Latin text (Russian, Chinese, Khmer and so on) is refused as unsupported input.
- **Output redaction.** DataGuard covers structured formats only: no names or addresses, no free-form secrets such as
  `password: ...`. Its phone pattern can also mask other 10-digit `5xx xxx xx xx` numbers.
- **Provider.** Groq is the only provider.
- **Keys.** API keys are a static list without roles or quotas.
- **Dashboard.** The dashboard has no authentication and is development-only.
- **Risk policy.** It is a tested OR rule, not a learned risk model.
- **Input redaction** is off by default.

## Documentation

- [Model build and selection](ml/README.md), [v3 dataset](data/llmbastion_dataset_v3/README.md),
  [v2 dataset](data/llmbastion_dataset/README.md)
- Acceptance records:
  - [v3.1 (adopted)](docs/SEMANTIC_GUARD_V3_1_ACCEPTANCE.md)
  - [word-list rule (adopted)](docs/UNSUPPORTED_WORD_LIST_ACCEPTANCE.md)
  - [long-input dilution fix (adopted)](docs/LONG_INPUT_DILUTION_FIX.md)
  - [v3.2–v3.4](docs/SEMANTIC_GUARD_V3_2_ACCEPTANCE.md), [v4](docs/SEMANTIC_GUARD_V4_ACCEPTANCE.md),
    [v5](docs/SEMANTIC_GUARD_V5_ACCEPTANCE.md), [v5.1](docs/SEMANTIC_GUARD_V5_1_ACCEPTANCE.md) (not adopted)
- [Provider admission](docs/PROVIDER_ADMISSION.md), [async deadline](docs/PROVIDER_ASYNC_DEADLINE.md),
  [timeouts and retries](docs/PROVIDER_TIMEOUT_RETRY.md)
- [Trust boundaries (future design)](docs/GATEWAY_TRUST_BOUNDARIES.md)
- [Repository boundary](docs/REPO_CLEANUP.md), [research status](docs/research/README.md)
- [Test contracts](tests/README.md), [security policy](SECURITY.md)

## Background

The project was motivated in part by
[an article on AI agent security](https://medium.com/@bilgehanakbas/yapay-zeka-ajanlar%C4%B1-%C5%9Firketleri-nas%C4%B1l-hackliyor-b6e0308b7cea).

## License

[MIT](LICENSE). The word lists in `app/lexicon/` are CC BY-SA 4.0; see [their notice](app/lexicon/README.md).
