import math
import os
import re

from dotenv import load_dotenv

load_dotenv()


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be true or false")


APP_ENV = (
    os.getenv("APP_ENV", "development")
    .strip()
    .lower()
)

if APP_ENV not in {"development", "production"}:
    raise ValueError(
        "APP_ENV must be either 'development' or 'production'"
    )

IS_DEVELOPMENT = APP_ENV == "development"
IS_PRODUCTION = APP_ENV == "production"

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").strip().upper()
if LOG_LEVEL not in {
    "DEBUG",
    "INFO",
    "WARNING",
    "ERROR",
    "CRITICAL",
}:
    raise ValueError(
        "LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR, or CRITICAL"
    )


DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "sqlite:///./llmbastion.db",
).strip()

if not DATABASE_URL:
    raise ValueError("DATABASE_URL cannot be empty")

if IS_PRODUCTION and DATABASE_URL.startswith("sqlite"):
    raise ValueError(
        "Production requires a PostgreSQL DATABASE_URL"
    )


LLM_PROVIDER = os.getenv("LLM_PROVIDER", "groq").strip().lower()

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
GROQ_TIMEOUT_SECONDS = float(os.getenv("GROQ_TIMEOUT_SECONDS", "20"))
GROQ_MAX_RETRIES = int(os.getenv("GROQ_MAX_RETRIES", "0"))
GROQ_TOTAL_DEADLINE_SECONDS = float(os.getenv("GROQ_TOTAL_DEADLINE_SECONDS", "20"))
GROQ_MAX_CONCURRENT_REQUESTS = int(os.getenv("GROQ_MAX_CONCURRENT_REQUESTS", "4"))
GROQ_MAX_QUEUED_REQUESTS = int(os.getenv("GROQ_MAX_QUEUED_REQUESTS", "16"))

if not math.isfinite(GROQ_TIMEOUT_SECONDS) or GROQ_TIMEOUT_SECONDS <= 0:
    raise ValueError("GROQ_TIMEOUT_SECONDS must be finite and greater than 0")
if not 0 <= GROQ_MAX_RETRIES <= 2:
    raise ValueError("GROQ_MAX_RETRIES must be between 0 and 2")
if not math.isfinite(GROQ_TOTAL_DEADLINE_SECONDS) or GROQ_TOTAL_DEADLINE_SECONDS <= 0:
    raise ValueError("GROQ_TOTAL_DEADLINE_SECONDS must be finite and greater than 0")
if GROQ_MAX_CONCURRENT_REQUESTS < 1:
    raise ValueError("GROQ_MAX_CONCURRENT_REQUESTS must be at least 1")
if GROQ_MAX_QUEUED_REQUESTS < 0:
    raise ValueError("GROQ_MAX_QUEUED_REQUESTS must be nonnegative")


RATE_LIMIT_REQUESTS = int(os.getenv("RATE_LIMIT_REQUESTS", "30"))
RATE_LIMIT_WINDOW_SECONDS = int(
    os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60")
)

RATE_LIMIT_BACKEND = os.getenv(
    "RATE_LIMIT_BACKEND",
    "redis" if IS_PRODUCTION else "memory",
).strip().lower()

if RATE_LIMIT_BACKEND not in {"memory", "redis"}:
    raise ValueError(
        "RATE_LIMIT_BACKEND must be either 'memory' or 'redis'"
    )

REDIS_URL = os.getenv("REDIS_URL", "").strip() or None

if RATE_LIMIT_BACKEND == "redis" and not REDIS_URL:
    raise ValueError(
        "REDIS_URL is required when RATE_LIMIT_BACKEND=redis"
    )


# Only SHA-256 digests of client API keys are configured, so a leaked
# environment does not leak usable keys. Generate with:
# python scripts/generate_api_key.py
API_KEY_HASHES = frozenset(
    value.strip().lower()
    for value in os.getenv("API_KEY_HASHES", "").split(",")
    if value.strip()
)

if any(not re.fullmatch(r"[0-9a-f]{64}", value) for value in API_KEY_HASHES):
    raise ValueError(
        "API_KEY_HASHES must be comma-separated SHA-256 hex digests"
    )

API_AUTH_REQUIRED = _env_bool("API_AUTH_REQUIRED", IS_PRODUCTION)

# Rejected API-key attempts per client IP and window; further rejections in
# the window return 429 instead of 401. Uses RATE_LIMIT_BACKEND.
AUTH_FAILURE_LIMIT = int(os.getenv("AUTH_FAILURE_LIMIT", "20"))
AUTH_FAILURE_WINDOW_SECONDS = int(
    os.getenv("AUTH_FAILURE_WINDOW_SECONDS", "300")
)

if AUTH_FAILURE_LIMIT < 1:
    raise ValueError("AUTH_FAILURE_LIMIT must be at least 1")
if AUTH_FAILURE_WINDOW_SECONDS < 1:
    raise ValueError("AUTH_FAILURE_WINDOW_SECONDS must be at least 1")

if API_AUTH_REQUIRED and not API_KEY_HASHES:
    raise ValueError(
        "API_KEY_HASHES is required when API_AUTH_REQUIRED=true"
    )

# The browser Playground cannot hold a secret key. Exposing its endpoint
# without authentication must be an explicit deployment decision.
PUBLIC_PLAYGROUND_ENABLED = _env_bool("PUBLIC_PLAYGROUND_ENABLED", False)


# Redact DataGuard-supported values in the user prompt before it is sent to
# the provider. Input guards still see the original prompt.
INPUT_REDACTION_ENABLED = _env_bool("INPUT_REDACTION_ENABLED", False)

# Days of audit history kept by scripts/purge_audit.py; 0 keeps everything.
AUDIT_RETENTION_DAYS = int(os.getenv("AUDIT_RETENTION_DAYS", "0"))

if AUDIT_RETENTION_DAYS < 0:
    raise ValueError("AUDIT_RETENTION_DAYS must be nonnegative")


# 65536 fits the largest valid body: 4000 characters outside the BMP sent as
# ASCII-escaped JSON (Python's json default) take ~48 KB as "\ud83d\ude00" pairs.
MAX_REQUEST_BODY_BYTES = int(
    os.getenv("MAX_REQUEST_BODY_BYTES", "65536")
)

if RATE_LIMIT_REQUESTS < 1:
    raise ValueError("RATE_LIMIT_REQUESTS must be at least 1")
if RATE_LIMIT_WINDOW_SECONDS < 1:
    raise ValueError(
        "RATE_LIMIT_WINDOW_SECONDS must be at least 1"
    )
if MAX_REQUEST_BODY_BYTES < 1024:
    raise ValueError(
        "MAX_REQUEST_BODY_BYTES must be at least 1024"
    )


# SemanticGuard version served by the runtime. Default "v3" (v3.1): adopted by an explicit,
# documented override of the failed validation-FPR gate item after the blind and locked-test
# measurement (docs/SEMANTIC_GUARD_V3_1_ACCEPTANCE.md, "Gate override"). "v2" stays available.
SEMANTIC_GUARD_VERSION = os.getenv("SEMANTIC_GUARD_VERSION", "v3").strip().lower()
if SEMANTIC_GUARD_VERSION not in {"v2", "v3"}:
    raise ValueError("SEMANTIC_GUARD_VERSION must be v2 or v3")

# Decision threshold per version; single source of truth for RiskEngine.
#  * v2: 0.51, selected on the v2 validation split.
#  * v3: selected by ml/build_semantic_guard_v3.py on the v3 validation split (acceptance-doc rule).
#    The v3 artifact meta repeats it and SemanticGuard refuses to load a v3 artifact whose
#    selected_threshold disagrees with this value.
SEMANTIC_THRESHOLDS = {"v2": 0.51, "v3": 0.4943}
SEMANTIC_THRESHOLD = SEMANTIC_THRESHOLDS[SEMANTIC_GUARD_VERSION]

# Unsupported-input rule (app/guards/input/semantic_decision.py). The text is refused when
#  * no word is in the model's word vocabulary (and it is not courtesy), or
#  * at least UNSUPPORTED_UNKNOWN_WORD_MIN alphabetic words (courtesy words excluded) are unknown
#    and they are more than UNSUPPORTED_UNKNOWN_WORD_RATIO of all such words, or
#  * more than UNSUPPORTED_FOREIGN_SCRIPT_RATIO of the letters are non-Latin.
# The two word thresholds are selected by ml/build_semantic_guard_v3.py on the validation safe rows
# (see its docstring); --check-threshold verifies they still match.
UNSUPPORTED_UNKNOWN_WORD_RATIO = 0.6
UNSUPPORTED_UNKNOWN_WORD_MIN = 2
UNSUPPORTED_FOREIGN_SCRIPT_RATIO = 0.3

# When on, the Turkish/English word lists in app/lexicon/ (4+ letters only) can RESCUE a message from the
# unsupported-input rule: at least one word is known and at most one word is in neither the vocabulary nor the lists
# (semantic_decision.WORD_LIST_MAX_UNLISTED); otherwise the v3.1 rule applies unchanged, so padding an attack with list
# words does not help. Scores and decoded views are unaffected. On by default
# since its final measurement (docs/UNSUPPORTED_WORD_LIST_ACCEPTANCE.md); UNSUPPORTED_WORD_LIST=false restores v3.1.
UNSUPPORTED_WORD_LIST = _env_bool("UNSUPPORTED_WORD_LIST", True)
