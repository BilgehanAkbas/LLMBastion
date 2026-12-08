import importlib
import json
import logging
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main
from app.core.observability import StructuredJsonFormatter
from app.core.routes import PUBLIC_GATEWAY_POST_PATHS
from app.models import Base
from app.routers import gateway
from app.services.api_auth import hash_api_key
from app.services.rate_limiter import FixedWindowRateLimiter


KEY = "lbk_test-client-key"
OTHER_KEY = "lbk_other-client-key"
PAYLOADS = {
    "/v1/guard": {"input": "Explain how HTTPS works."},
    "/api/v1/chat": {"message": "Explain how HTTPS works."},
    "/v1/chat/completions": {
        "messages": [{"role": "user", "content": "Explain how HTTPS works."}],
    },
}


class RecordingLimiter(FixedWindowRateLimiter):
    def __init__(self, limit=30):
        super().__init__(limit=limit, window_seconds=60)
        self.keys = []

    def check(self, key):
        self.keys.append(key)
        return super().check(key)


def build_client(
    monkeypatch, *, keys=(KEY,), public_playground=False, limiter=None, auth_failure_limiter=None,
):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    application = main.create_app(
        "production",
        rate_limiter=limiter or RecordingLimiter(),
        auth_failure_limiter=auth_failure_limiter,
        require_api_key=True,
        api_key_hashes=frozenset(hash_api_key(key) for key in keys),
        public_playground=public_playground,
    )

    def database():
        with sessions() as session:
            yield session

    application.dependency_overrides[gateway.get_db] = database
    monkeypatch.setattr(gateway.provider, "generate", AsyncMock(return_value="ok"))
    return TestClient(application)


def bearer(key):
    return {"Authorization": f"Bearer {key}"}


@pytest.mark.parametrize("path", sorted(PUBLIC_GATEWAY_POST_PATHS))
@pytest.mark.parametrize("headers", [
    {},
    bearer("lbk_wrong"),
    {"Authorization": f"Basic {KEY}"},
    {"Authorization": "Bearer "},
    {"X-API-Key": KEY},
])
def test_missing_or_invalid_key_is_rejected_before_guards(monkeypatch, path, headers):
    client = build_client(monkeypatch)
    response = client.post(path, json=PAYLOADS[path], headers=headers)

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "unauthorized"
    gateway.provider.generate.assert_not_awaited()


@pytest.mark.parametrize("path", sorted(PUBLIC_GATEWAY_POST_PATHS))
def test_valid_key_reaches_gateway(monkeypatch, path):
    client = build_client(monkeypatch, keys=(OTHER_KEY, KEY))
    response = client.post(path, json=PAYLOADS[path], headers=bearer(KEY))

    assert response.status_code == 200


def test_rate_limit_is_per_key_not_per_ip(monkeypatch):
    limiter = RecordingLimiter(limit=1)
    client = build_client(monkeypatch, keys=(KEY, OTHER_KEY), limiter=limiter)

    first = client.post("/v1/guard", json=PAYLOADS["/v1/guard"], headers=bearer(KEY))
    second = client.post("/v1/guard", json=PAYLOADS["/v1/guard"], headers=bearer(KEY))
    other = client.post("/v1/guard", json=PAYLOADS["/v1/guard"], headers=bearer(OTHER_KEY))

    assert (first.status_code, second.status_code, other.status_code) == (200, 429, 200)
    assert limiter.keys == [
        f"api_key:{hash_api_key(KEY)[:12]}",
        f"api_key:{hash_api_key(KEY)[:12]}",
        f"api_key:{hash_api_key(OTHER_KEY)[:12]}",
    ]
    assert all(KEY not in key and OTHER_KEY not in key for key in limiter.keys)


def test_rejected_requests_do_not_consume_rate_limit(monkeypatch):
    limiter = RecordingLimiter()
    client = build_client(monkeypatch, limiter=limiter)

    client.post("/v1/guard", json=PAYLOADS["/v1/guard"])

    assert limiter.keys == []


def test_repeated_failed_auth_from_one_ip_returns_429(monkeypatch):
    failures = RecordingLimiter(limit=2)
    client = build_client(monkeypatch, auth_failure_limiter=failures)

    codes = [
        client.post("/v1/guard", json=PAYLOADS["/v1/guard"], headers=bearer("lbk_wrong")).status_code
        for _ in range(3)
    ]
    blocked = client.post("/v1/guard", json=PAYLOADS["/v1/guard"])

    assert codes == [401, 401, 429]
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limit_exceeded"
    assert int(blocked.headers["Retry-After"]) >= 1
    assert all(key.startswith("auth_failure:") for key in failures.keys)
    assert all("lbk_wrong" not in key for key in failures.keys)
    gateway.provider.generate.assert_not_awaited()


def test_valid_key_does_not_consume_failed_auth_budget(monkeypatch):
    failures = RecordingLimiter(limit=1)
    client = build_client(monkeypatch, auth_failure_limiter=failures)

    for _ in range(3):
        assert client.post(
            "/v1/guard", json=PAYLOADS["/v1/guard"], headers=bearer(KEY),
        ).status_code == 200

    assert failures.keys == []


def test_failed_auth_limiter_outage_still_rejects_with_401(monkeypatch):
    class BrokenLimiter(RecordingLimiter):
        def check(self, key):
            raise ConnectionError("redis down")

    client = build_client(monkeypatch, auth_failure_limiter=BrokenLimiter())

    response = client.post("/v1/guard", json=PAYLOADS["/v1/guard"], headers=bearer("lbk_wrong"))

    assert response.status_code == 401
    gateway.provider.generate.assert_not_awaited()


def test_public_playground_exempts_only_playground_endpoint(monkeypatch):
    limiter = RecordingLimiter()
    client = build_client(monkeypatch, public_playground=True, limiter=limiter)

    playground = client.post("/api/v1/chat", json=PAYLOADS["/api/v1/chat"])
    guard = client.post("/v1/guard", json=PAYLOADS["/v1/guard"])
    completions = client.post(
        "/v1/chat/completions",
        json=PAYLOADS["/v1/chat/completions"],
    )

    assert playground.status_code == 200
    assert (guard.status_code, completions.status_code) == (401, 401)
    # Anonymous Playground traffic still falls back to the per-IP limit.
    assert limiter.keys == ["testclient"]


def test_operational_routes_do_not_require_a_key(monkeypatch):
    client = build_client(monkeypatch)

    assert client.get("/health").status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/playground").status_code == 200


def test_auth_rejection_log_never_contains_the_key(monkeypatch):
    lines = []
    handler = logging.Handler()
    handler.setFormatter(StructuredJsonFormatter())
    handler.emit = lambda record: lines.append(handler.format(record))
    auth_logger = logging.getLogger("app.services.api_auth")
    auth_logger.addHandler(handler)
    try:
        client = build_client(monkeypatch)
        client.post("/v1/guard", json=PAYLOADS["/v1/guard"], headers=bearer("lbk_leaked-guess"))
    finally:
        auth_logger.removeHandler(handler)

    events = [json.loads(line) for line in lines]
    assert [(e["event"], e["auth_reason"]) for e in events] == [("auth.rejected", "invalid")]
    assert "lbk_leaked-guess" not in "".join(lines)


def test_required_auth_without_keys_fails_at_startup():
    with pytest.raises(ValueError, match="api_key_hashes"):
        main.create_app(
            "production",
            rate_limiter=RecordingLimiter(),
            require_api_key=True,
            api_key_hashes=frozenset(),
        )


def test_auth_is_optional_when_not_required():
    application = main.create_app(
        "development",
        rate_limiter=RecordingLimiter(),
        require_api_key=False,
    )
    middleware = [entry.cls.__name__ for entry in application.user_middleware]
    assert "ApiKeyAuthMiddleware" not in middleware


@pytest.mark.parametrize("env,error", [
    ({"APP_ENV": "production", "DATABASE_URL": "postgresql://db/x", "REDIS_URL": "redis://r",
      "API_KEY_HASHES": ""}, "API_KEY_HASHES is required"),
    ({"API_KEY_HASHES": "not-a-digest"}, "SHA-256"),
    ({"API_AUTH_REQUIRED": "maybe"}, "true or false"),
    ({"AUTH_FAILURE_LIMIT": "0"}, "AUTH_FAILURE_LIMIT"),
    ({"AUTH_FAILURE_WINDOW_SECONDS": "0"}, "AUTH_FAILURE_WINDOW_SECONDS"),
])
def test_config_rejects_unsafe_auth_settings(monkeypatch, env, error):
    from app.core import config

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("API_AUTH_REQUIRED", raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    try:
        with pytest.raises(ValueError, match=error):
            importlib.reload(config)
    finally:
        monkeypatch.undo()
        importlib.reload(config)


def test_config_defaults_require_auth_only_in_production(monkeypatch):
    from app.core import config

    digest = hash_api_key(KEY)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql://db/x")
    monkeypatch.setenv("REDIS_URL", "redis://r")
    monkeypatch.setenv("API_KEY_HASHES", f" {digest.upper()} , ")
    monkeypatch.delenv("API_AUTH_REQUIRED", raising=False)
    try:
        importlib.reload(config)
        assert config.API_AUTH_REQUIRED is True
        assert config.API_KEY_HASHES == frozenset({digest})
        assert config.PUBLIC_PLAYGROUND_ENABLED is False
    finally:
        monkeypatch.undo()
        importlib.reload(config)
