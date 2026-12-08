FROM python:3.12-slim

WORKDIR /code

COPY requirements.txt /code/requirements.txt

RUN pip install --no-cache-dir --upgrade -r /code/requirements.txt

COPY . /code

# The frozen v2 artifact stays available for SEMANTIC_GUARD_VERSION=v2 (built from its training split only).
# Built first: the v3 build scores it as the validation baseline.
RUN python ml/build_semantic_guard_v2_artifact.py

# The runtime serves SemanticGuard v3.1 by default (SEMANTIC_GUARD_VERSION=v3). --check-threshold fails
# the build when the fresh selection disagrees with SEMANTIC_THRESHOLDS["v3"] in app/core/config.py, and
# the runtime re-verifies its sha256 and threshold before loading it. /ready verifies the selected version.
RUN python ml/build_semantic_guard_v3.py --check-threshold

# Fail safe: a plain `docker run` starts in production mode (API keys required, dashboard and docs off,
# PostgreSQL required). Set APP_ENV=development explicitly for local experiments. Set after the build
# steps above, which import the configuration without production secrets.
ENV APP_ENV=production

# Run as an unprivileged user; the image files stay root-owned and read-only for the app.
RUN useradd --create-home --uid 10001 llmbastion
USER llmbastion

EXPOSE 8000

# Production schema changes are explicit and versioned through Alembic.
# Hosting platforms (Render, Railway, Fly.io) inject PORT; local runs use 8000.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --no-access-log"]
