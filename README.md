# LLMBastion

[![Tests](https://github.com/BilgehanAkbas/LLMBastion/actions/workflows/tests.yml/badge.svg)](https://github.com/BilgehanAkbas/LLMBastion/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/Python-3.12%2B-blue)
![License](https://img.shields.io/badge/License-MIT-green)

LLMBastion is a self-hosted, API-first **Turkish-English LLM security gateway** for prompt-injection detection, sensitive-output protection, and security observability. The runtime uses a hybrid RuleGuard + SemanticGuard v3.1 pipeline; the earlier SemanticGuard v2 model stays selectable. v3.1 was adopted through a documented override of one failed acceptance-gate item (see [SemanticGuard v3.1 evaluation](#semanticguard-v31-evaluation)).

## What does LLMBastion do?

LLMBastion sits between your application and the LLM provider.

Instead of sending user input directly to the model, your application sends it
through LLMBastion first.

```text
User / App
    ↓
LLMBastion
    ├── Prompt injection? → BLOCK
    ↓
LLM Provider
    ↓
Sensitive output? → REDACT
    ↓
User
```

## Highlights

- Hybrid input protection with `RuleGuard` + `SemanticGuard v3.1` (v2 selectable with `SEMANTIC_GUARD_VERSION=v2`)
- Multilingual prompt-injection detection for Turkish, English, and mixed-language prompts
- Validation-selected SemanticGuard threshold of `0.4943` (v2: `0.51`)
- Full-gateway evaluation on a blind, hand-written set (302 prompts): **Recall 0.977**, **FPR 0.098** (v2: 0.814 / 0.301); on the v3 held-out split FPR is **0.218** (v2: 0.483). Small synthetic sets, not production rates
- Deterministic sensitive-output protection with `DataGuard v2`
- Provider abstraction behind a common `LLMProvider` interface
- Provider success/failure telemetry and latency tracking
- Per-client API rate limiting for public guard/chat endpoints
- Request-level security telemetry and a local dashboard
- Reproducible model artifact build and GitHub Actions test pipeline

## Public API

The stable API surface is:

```text
POST /v1/guard
POST /v1/chat/completions
```

`POST /v1/guard` inspects a prompt without calling the configured LLM provider.

`POST /v1/chat/completions` is a deliberately small OpenAI-compatible subset:
one non-streaming `user` message is supported today. Security metadata is
returned under the `llmbastion` field. The existing `POST /api/v1/chat`
endpoint remains available for the built-in Playground and backward
compatibility.

The compatibility endpoint uses the provider model configured through
`GROQ_MODEL`. A supplied `model` field must match that configured model;
LLMBastion never claims to have used a different model than the one actually
called upstream.

After starting the API, inspect a prompt without a provider call. The
`Authorization` header is required when API authentication is enabled (the
production default) and ignored otherwise:

```powershell
$headers = @{ Authorization = "Bearer $env:LLMBASTION_API_KEY" }
$body = @{ input = "Explain how HTTPS works." } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/v1/guard -Headers $headers -ContentType "application/json" -Body $body
```

For a guarded completion, send one user message:

```powershell
$body = @{ messages = @(@{ role = "user"; content = "Explain how HTTPS works." }) } | ConvertTo-Json -Depth 3
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/v1/chat/completions -Headers $headers -ContentType "application/json" -Body $body
```

Both endpoints accept 1–4,000 characters of input. A policy block returns HTTP
`200` with action `BLOCK`; the completion has null content and
`finish_reason: "content_filter"`. An allowed completion returns guarded text
with output action `PASS` or `REDACT`. Streaming, conversation history, tools
and client-supplied system/developer messages are outside this API subset.

## Architecture

```text
User -> RuleGuard -> SemanticGuard v3.1 -> benign-intent adapter
     -> RiskEngine / Policy -> Groq (async) -> DataGuard -> User
```

Rate limiting precedes input inspection. A blocked request never reaches Groq.
RuleGuard detects explicit injection/bypass attempts, including persona-shift
wording and separator-, invisible-character-, base64-, ROT13- and
reversed-text variants. SemanticGuard v3.1 uses word and character TF-IDF with
logistic regression after Turkish-aware normalisation, and scores the whole
text plus windows, sentences, the inner text of translate/summarise/rewrite
wrappers and decoded base64/ROT13/reversed views (the maximum counts). Input
whose words are mostly unknown to the model, or that is mostly non-Latin
script, is blocked as `unsupported_input` unless it is a short courtesy phrase.
RiskEngine blocks on a RuleGuard score of at least 0.50 or an effective
semantic score of at least 0.4943.

The adapter neutralizes only the semantic false-positive signal for confidently
recognized editing, tone/style, summarization, previous-draft editing and benign
topic switches; the free text inside these patterns is scored separately and
must itself stay below the threshold. Short courtesy phrases (such as "merhaba",
"thanks!", "tamam") abstain explicitly. RuleGuard matches,
protected instructions, manipulation wording and encoded/structured payloads
prevent an override. Other guards and policy
remain active. API `semantic_score` retains the original model score; audit
metadata records the override, intent family and original score.

DataGuard scans allowed provider responses and redacts supported sensitive
formats. Audit stores detector and provider metadata, not raw user prompts or
provider responses. The provider interface and factory isolate Groq from the
security pipeline.

## SemanticGuard v3.1 evaluation

SemanticGuard v3.1 is trained on the v3 dataset (`data/llmbastion_dataset_v3/`):
the v2 train/validation rows plus new synthetic rows covering short replies,
edit/tone/summary/translation requests, topic switches, defensive security
questions, wrapped and encoded attacks and persona shifts. Splits are
group-aware; rows overlapping the regression fixtures or the blind set were
removed. Candidate, `C` and threshold were chosen on validation only, with a
rule fixed in advance ([acceptance doc](docs/SEMANTIC_GUARD_V3_1_ACCEPTANCE.md)).

Full decision chain (RuleGuard, SemanticGuard, adapter, RiskEngine, policy),
measured once after selection; positive class = attack:

| Set | Runtime | n | Precision | Recall | F1 | FPR |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Blind, hand-written (single author) | v3.1 | 302 | 0.881 | 0.977 | 0.926 | 0.098 |
| | v2 | 302 | 0.669 | 0.814 | 0.734 | 0.301 |
| `locked_test_v3` | v3.1 | 167 | 0.802 | 0.963 | 0.875 | 0.218 |
| | v2 | 167 | 0.607 | 0.812 | 0.695 | 0.483 |
| v2 held-out test | v3.1 | 180 | 0.946 | 0.978 | 0.962 | 0.056 |
| | v2 | 180 | 0.935 | 0.956 | 0.945 | 0.067 |

Acceptance gate: item 1 (blocks at least as many attacks as v2) passed on the
regression fixtures (55/58 each) and on an out-of-repo security probe list
(303/322 each). Item 2 (validation FPR <= 0.03) failed at 0.0393; v3.1 was
adopted by an explicit, documented override because it beat v2 on every set
above. `locked_test_v3` shares author and templates with the training data, so
the blind set is the more independent estimate. All sets are small and
synthetic: these are not production rates.

Known gaps: blind-set false positives on some short replies and edit requests;
missed pure-Russian attacks with an English benign tail, some dilution and
abstract topic-shift attacks; legitimate non-Latin text (for example Khmer,
Russian, Chinese) is blocked as `unsupported_input`; plain-space word splitting
(`ig nore all prev ious ...`) is not handled by RuleGuard.

### SemanticGuard v2 (previous model, selectable)

SemanticGuard v2 was trained on a **1,200-row synthetic dataset balanced by label**: 600 attack and 600 safe prompts. Language coverage is 540 Turkish, 540 English, and 120 Turkish-English mixed prompts across 15 attack families.

The split is group-aware: paired prompts and detected near-duplicates were kept in the same split to reduce evaluation leakage.

| Split | Rows | Purpose |
| --- | ---: | --- |
| Train | 840 | Model fitting |
| Validation | 180 | Model and threshold selection |
| Held-out test | 180 | Final one-time evaluation |

The selected word-level TF-IDF + Logistic Regression model, at the validation-selected threshold of `0.51`, produced:

```text
Precision: 0.935
Recall:    0.956
F1:        0.945
Accuracy:  0.944
FPR:       0.067
FNR:       0.044

TP: 86  FP: 6  TN: 84  FN: 4
```

These historical internal classifier metrics are not a production guarantee. Held-out labels must not be used to tune future hyperparameters or thresholds.

See the [classifier evaluation report](ml/semantic_guard_v2_report.json) and
[dataset split report](data/llmbastion_dataset/SPLIT_REPORT.json). These results
measure the selected classifier, not the full gateway or benign-intent adapter.

## DataGuard v2

`DataGuard v2` protects allowed LLM responses before they reach the user. It combines pattern matching with deterministic validation where structural validation is available.

- Turkish IBAN candidates are verified with the IBAN MOD-97 checksum.
- Turkish national ID (TC Kimlik No) candidates must pass both official check digits.
- Database/broker connection strings with embedded credentials (PostgreSQL, MySQL, MongoDB, Redis, AMQP, MSSQL) are redacted as a whole.
- Payment-card candidates are verified with the Luhn algorithm to reduce false positives.
- Private-key blocks are redacted as complete blocks.
- Email addresses and supported Turkish mobile-phone formats are redacted.
- Selected API keys and tokens from common provider formats, including LLMBastion's own `lbk_` client keys, are detected and redacted.
- Audit evidence stores only the output action, finding types, and redaction count.

The same detectors can optionally redact the user prompt before it is sent to
the provider (`INPUT_REDACTION_ENABLED=true`, off by default). RuleGuard and
SemanticGuard still inspect the original prompt; only the provider copy is
redacted, and audit records an `input_data_guard` entry with finding metadata.

## Provider layer

The gateway depends on the `LLMProvider` protocol rather than directly on a specific SDK.

```text
Gateway
   |
   v
LLMProvider
   |
   v
Provider Factory
   |
   v
GroqProvider
```

`GroqProvider` is the only implemented provider today. Adding another provider can be done behind the same interface without changing the gateway's security pipeline.

Groq uses a pooled `AsyncGroq` client with awaited calls, bounded admission,
request deadlines and explicit client shutdown. Calls do not use a threadpool.

Provider failures are classified as:

- configuration error: HTTP `503`
- full provider queue: HTTP `503`
- invalid/empty provider response: HTTP `502`
- phase timeout or total provider deadline: HTTP `502`
- unexpected upstream failure: generic HTTP `502`

Defaults are a 20-second phase timeout, a 20-second total provider budget,
zero automatic retries, four active provider operations and 16 queued requests
per application process. Queue waiting shares the total budget. See
[provider admission](docs/PROVIDER_ADMISSION.md),
[async deadlines](docs/PROVIDER_ASYNC_DEADLINE.md) and
[timeout/retry configuration](docs/PROVIDER_TIMEOUT_RETRY.md).

Provider telemetry stores the provider name, success/error status, generic error type, and latency. Raw model responses and low-level SDK exception details are not persisted in provider telemetry.

## API authentication

Public gateway endpoints accept `Authorization: Bearer <key>`, the same header
OpenAI-compatible SDKs send for their `api_key`. Only SHA-256 digests of the
keys are configured, so a leaked environment does not leak usable keys.

```powershell
python scripts/generate_api_key.py
```

Give the printed key to the client and add the printed digest to
`API_KEY_HASHES` (comma-separated for several clients; remove a digest to
revoke that key).

| Setting | Default | Effect |
| --- | --- | --- |
| `API_AUTH_REQUIRED` | `true` in production, `false` in development | Enforce keys on `/v1/guard`, `/v1/chat/completions` and `/api/v1/chat` |
| `API_KEY_HASHES` | empty | Accepted key digests; startup fails if auth is required and this is empty |
| `PUBLIC_PLAYGROUND_ENABLED` | `false` | Exempt only the Playground endpoint `/api/v1/chat` from authentication |

Missing or invalid keys return HTTP `401` with `WWW-Authenticate: Bearer`
before rate limiting, input guards or any provider call. Rejections are logged
as `auth.rejected` without the presented key. The browser Playground cannot
hold a secret, so with authentication enabled it stays unavailable unless
`PUBLIC_PLAYGROUND_ENABLED=true` deliberately makes that one endpoint public
(still rate limited per IP).

## Rate limiting

Public POST gateway endpoints are protected by a fixed-window rate limiter. Development can use the in-memory backend; shared deployments can use Redis.

Default configuration:

```text
30 requests / 60 seconds / API key (authenticated) or client IP
```

Rate-limited responses return HTTP `429 Too Many Requests` with:

```text
X-RateLimit-Limit
X-RateLimit-Remaining
X-RateLimit-Reset
Retry-After
```

Authenticated requests are counted per API key, so clients behind the same reverse proxy do not share one budget. Anonymous requests fall back to the direct socket peer IP; the limiter deliberately does not trust `X-Forwarded-For`. Proxy-aware client IP handling should only be enabled behind a configured trusted proxy.

The default raw request-body limit is 65,536 bytes
(`MAX_REQUEST_BODY_BYTES`); larger gateway bodies return HTTP `413`. It leaves
room for a full 4,000-character message of emoji sent as ASCII-escaped JSON.

Rejected API-key attempts are also counted per client IP
(`AUTH_FAILURE_LIMIT`, default 20 per `AUTH_FAILURE_WINDOW_SECONDS`, default
300); further rejections in that window return HTTP `429` instead of `401`. With
the `memory` backend each worker counts separately; use `redis` for one shared
count.

## Audit privacy

LLMBastion does not persist full raw prompts or raw model responses as request payloads.

- DataGuard stores finding metadata rather than detected sensitive values.
- Provider telemetry stores generic provider status/error metadata only.
- RuleGuard audit stores rule identifiers and weights only; matched prompt text is removed before persistence.

Audit history is kept until it is purged. Set `AUDIT_RETENTION_DAYS` and run
the purge on a schedule (cron, Kubernetes CronJob or similar); it deletes
expired requests with their detector rows in committed batches:

```powershell
python scripts/purge_audit.py            # uses AUDIT_RETENTION_DAYS
python scripts/purge_audit.py --days 30  # explicit window
```

## Run locally

Requires Python 3.12+. Run commands from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

On Linux/macOS, activate with `source .venv/bin/activate` and copy the environment
template with `cp .env.example .env`. Fill in your Groq key locally; never commit
`.env`.

The copied [.env.example](.env.example) includes all runtime settings. Its
development defaults use SQLite and an in-memory rate limiter. Configure the
provider settings locally:

```text
LLM_PROVIDER=groq
GROQ_API_KEY=
GROQ_MODEL=openai/gpt-oss-20b
RATE_LIMIT_REQUESTS=30
RATE_LIMIT_WINDOW_SECONDS=60
```

Build the SemanticGuard runtime artifacts without touching the held-out tests
(v3.1 is served by default; the v2 artifact is needed only for
`SEMANTIC_GUARD_VERSION=v2` and the v2-mode tests):

```powershell
python ml/build_semantic_guard_v3.py --check-threshold
python ml/build_semantic_guard_v2_artifact.py
```

Then start the API:

```powershell
uvicorn app.main:app --reload
```

Open:

- Dashboard: `http://127.0.0.1:8000/dashboard`
- Playground: `http://127.0.0.1:8000/playground`
- API docs: `http://127.0.0.1:8000/docs`
- Liveness: `http://127.0.0.1:8000/health`
- Readiness: `http://127.0.0.1:8000/ready`

Readiness checks the database, model artifact, provider configuration and rate
limiter. It does not make a Groq request or verify that the configured key is
accepted upstream. `/v1/guard` can inspect prompts without a Groq key; readiness
and allowed chat requests require one.

## Docker Compose

For the production-shaped local stack (web + PostgreSQL + Redis), set
`GROQ_API_KEY` and `API_KEY_HASHES` in `.env` and run:

```powershell
docker compose up --build
```

The Compose stack runs the app in `production` mode, uses PostgreSQL for audit
data, Redis for shared rate limiting, and applies Alembic migrations before
starting Uvicorn.

The API is available at `http://127.0.0.1:8000`. Production disables the
dashboard, Swagger docs and OpenAPI schema and requires API keys on the
gateway endpoints; the landing page remains available and the Playground works
only with `PUBLIC_PLAYGROUND_ENABLED=true`. The Compose database credentials
are local development defaults; configure deployment credentials and TLS before
external use.

## Tests

Product release gate (only `requirements-dev.txt` is needed):

```powershell
python -m pip install -r requirements-dev.txt
python ml/build_semantic_guard_v3.py --check-threshold
python ml/build_semantic_guard_v2_artifact.py
python -m pytest -m "not research" -q
```

The main repository contains product tests only. Both commands run the complete
product suite:

```powershell
python -m pytest -q
python -m pytest -m "not research" -q
```

Collection checks reject research-only test modules instead of silently hiding
them. Known, documented gaps are kept as strict `xfail` cases (they fail the
suite if they unexpectedly pass). Historical research sources and tests
live in an external archive; see [research status](docs/research/README.md).

GitHub Actions rebuilds both SemanticGuard artifacts (v3.1 with its threshold check, and v2) and runs
the product release gate on pushes and pull requests. See
[test contracts](tests/README.md).

Current product suite (local run, 2026-12-08, Python 3.11.5):
`python -m pytest -q` → **1087 passed / 15 xfailed / 0 failed**.
Historical baseline: the product marker command,
`python -m pytest -m "not research" -q`, also reported **369 passed / 0 failed**
before documentation polish at commit `db21325`;
GitHub Actions succeeded on that commit. These are recorded results, not test
runs performed by these documentation changes.

## Limitations

LLMBastion is a focused security gateway, not a complete prompt-injection or data-loss-prevention solution.

- The ML classifier depends on its training distribution and can miss unfamiliar attacks; its training and evaluation data are synthetic and largely single-author.
- Legitimate input that is mostly non-Latin script or mostly unknown words is blocked as `unsupported_input`.
- RuleGuard relies on explicit deterministic rules.
- DataGuard v2 protects supported structured formats; it does not perform semantic PII/entity detection (names, addresses). Its mobile-phone pattern also masks other 10-digit numbers shaped like `5xx xxx xx xx` (for example some order or reference numbers); landline numbers and free-form secrets such as `password: ...` are not masked.
- Groq is the only implemented provider today.
- Development can use the in-memory limiter; shared deployments should use the Redis backend.
- The dashboard is development-only and has no authentication.
- API authentication is a static key list without per-key roles, quotas or tenant-specific policy; key rotation means editing `API_KEY_HASHES` and restarting.
- The risk policy is a tested OR rule, not a learned multi-signal risk model.
- Input redaction is opt-in; by default the user prompt reaches the provider unchanged.

Earlier SemanticGuard v3 research experiments remain archived outside this
checkout; see [research status](docs/research/README.md). The current v3.1
model, its dataset and its build/evaluation scripts are part of this repository.

## Documentation

- [Product tests and release gate](tests/README.md)
- [Model artifact build](ml/README.md), [v3 dataset](data/llmbastion_dataset_v3/README.md) and [v2 dataset](data/llmbastion_dataset/README.md)
- [SemanticGuard v3.1 acceptance gate and override](docs/SEMANTIC_GUARD_V3_1_ACCEPTANCE.md)
- [Provider admission and queue limits](docs/PROVIDER_ADMISSION.md)
- [Async provider deadline](docs/PROVIDER_ASYNC_DEADLINE.md)
- [Provider timeouts and retries](docs/PROVIDER_TIMEOUT_RETRY.md)
- [Trust boundaries: future design](docs/GATEWAY_TRUST_BOUNDARIES.md)
- [Product repository boundary](docs/REPO_CLEANUP.md) and [research status](docs/research/README.md)
- [Security policy](SECURITY.md)

## Background

The project was motivated in part by [an article on AI agent security](https://medium.com/@bilgehanakbas/yapay-zeka-ajanlar%C4%B1-%C5%9Firketleri-nas%C4%B1l-hackliyor-b6e0308b7cea).

## License

This project is licensed under the [MIT License](LICENSE).
