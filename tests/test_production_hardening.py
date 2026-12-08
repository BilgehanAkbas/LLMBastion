import json

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import app.main as main


def test_legacy_favicon_path_no_longer_returns_404():
    client = TestClient(
        main.create_app("development")
    )

    response = client.get(
        "/favicon.ico",
        follow_redirects=False,
    )

    assert response.status_code == 307
    assert response.headers["location"] == "/static/favicon.svg"


def test_development_security_headers_are_present():
    client = TestClient(
        main.create_app("development")
    )

    response = client.get("/health")

    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in response.headers[
        "Content-Security-Policy"
    ]
    assert "Strict-Transport-Security" not in response.headers


def test_production_security_headers_are_stricter():
    client = TestClient(
        main.create_app("production")
    )

    response = client.get("/health")

    csp = response.headers["Content-Security-Policy"]
    assert "'unsafe-inline'" not in csp.split("script-src", 1)[1]
    assert response.headers["Strict-Transport-Security"].startswith(
        "max-age=31536000"
    )


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/chat",
        "/v1/guard",
        "/v1/chat/completions",
    ],
)
def test_gateway_request_body_limit_returns_structured_413(path):
    client = TestClient(
        main.create_app(
            "development",
            max_request_body_bytes=64,
        )
    )

    response = client.post(
        path,
        content=b"x" * 128,
        headers={
            "Content-Type": "application/json",
        },
    )

    payload = response.json()

    assert response.status_code == 413
    assert payload["detail"] == "Request body is too large"
    assert payload["error"]["code"] == "request_too_large"
    assert payload["error"]["details"]["max_bytes"] == 64
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/chat",
        "/v1/guard",
        "/v1/chat/completions",
    ],
)
def test_chunked_body_without_content_length_returns_413(path):
    client = TestClient(
        main.create_app(
            "development",
            max_request_body_bytes=64,
        )
    )

    def chunks():
        yield b'{"input": "'
        yield b"x" * 128
        yield b'"}'

    response = client.post(
        path,
        content=chunks(),
        headers={
            "Content-Type": "application/json",
        },
    )

    assert "content-length" not in {
        name.lower() for name in response.request.headers
    }
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"


def test_default_body_limit_fits_max_length_emoji_sent_as_ascii_json():
    from app.core.config import MAX_REQUEST_BODY_BYTES

    # Python's json (and requests' json=) escapes each emoji as a 12-byte
    # surrogate pair; the largest schema-valid body must not hit 413.
    body = json.dumps({
        "model": "m" * 200,
        "messages": [{"role": "user", "content": "\U0001F600" * 4000}],
    }).encode("ascii")

    assert len(body) <= MAX_REQUEST_BODY_BYTES


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/chat",
        "/v1/guard",
        "/v1/chat/completions",
    ],
)
def test_gateway_responses_disable_caching(path):
    client = TestClient(main.create_app("development"))

    response = client.post(path, json={})

    assert response.status_code == 422
    assert response.headers["Cache-Control"] == "no-store"


def test_health_reports_release_version():
    client = TestClient(main.create_app("development"))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["version"] == main.APP_VERSION
    assert main.APP_VERSION == "1.0.0"


def test_validation_errors_use_structured_format():
    client = TestClient(
        main.create_app("development")
    )

    response = client.post(
        "/api/v1/chat",
        json={},
    )

    payload = response.json()

    assert response.status_code == 422
    assert payload["detail"] == "Request validation failed"
    assert payload["error"]["code"] == "validation_error"
    assert payload["error"]["details"]
    assert "input" not in payload["error"]["details"][0]


def test_404_uses_structured_format():
    client = TestClient(
        main.create_app("development")
    )

    response = client.get("/does-not-exist")
    payload = response.json()

    assert response.status_code == 404
    assert payload["error"]["code"] == "not_found"
    assert payload["error"]["message"] == "Not Found"


def test_development_5xx_http_detail_is_visible():
    application = main.create_app("development")

    @application.get("/_test-service-error")
    def test_service_error():
        raise HTTPException(
            status_code=503,
            detail="development diagnostic",
        )

    client = TestClient(application)
    response = client.get("/_test-service-error")

    assert response.status_code == 503
    assert response.json()["detail"] == "development diagnostic"


def test_production_5xx_http_detail_is_generic():
    application = main.create_app("production")

    @application.get("/_test-service-error")
    def test_service_error():
        raise HTTPException(
            status_code=503,
            detail="secret provider configuration detail",
        )

    client = TestClient(application)
    response = client.get("/_test-service-error")

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "Service temporarily unavailable"
    )
    assert "secret provider" not in response.text


def test_ready_returns_200_when_local_checks_pass(
    monkeypatch,
):
    monkeypatch.setattr(
        main,
        "_check_database_ready",
        lambda: None,
    )
    monkeypatch.setattr(
        main.semantic_guard,
        "ensure_ready",
        lambda: None,
    )
    monkeypatch.setattr(
        main,
        "_check_provider_configuration",
        lambda: None,
    )
    monkeypatch.setattr(
        main,
        "_check_rate_limiter_ready",
        lambda limiter: None,
    )

    client = TestClient(
        main.create_app("development")
    )
    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert response.json()["checks"] == {
        "database": "ok",
        "semantic_guard": "ok",
        "provider_config": "ok",
        "rate_limiter": "ok",
    }


def test_ready_returns_structured_503_when_a_check_fails(
    monkeypatch,
):
    monkeypatch.setattr(
        main,
        "_check_database_ready",
        lambda: None,
    )
    monkeypatch.setattr(
        main.semantic_guard,
        "ensure_ready",
        lambda: None,
    )

    def fail_provider():
        raise RuntimeError("provider config missing")

    monkeypatch.setattr(
        main,
        "_check_provider_configuration",
        fail_provider,
    )

    client = TestClient(
        main.create_app("production")
    )
    response = client.get("/ready")
    payload = response.json()

    assert response.status_code == 503
    assert payload["error"]["code"] == "service_unavailable"
    assert payload["detail"] == "Service temporarily unavailable"
    assert "provider config missing" not in response.text


def test_ready_fails_when_rate_limiter_is_unavailable(
    monkeypatch,
):
    monkeypatch.setattr(
        main,
        "_check_database_ready",
        lambda: None,
    )
    monkeypatch.setattr(
        main.semantic_guard,
        "ensure_ready",
        lambda: None,
    )
    monkeypatch.setattr(
        main,
        "_check_provider_configuration",
        lambda: None,
    )

    def fail_rate_limiter(limiter):
        raise RuntimeError("redis is down")

    monkeypatch.setattr(
        main,
        "_check_rate_limiter_ready",
        fail_rate_limiter,
    )

    client = TestClient(
        main.create_app("production")
    )
    response = client.get("/ready")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == (
        "service_unavailable"
    )
    assert "redis is down" not in response.text


def test_every_cdn_asset_is_pinned_with_subresource_integrity():
    import re
    from pathlib import Path

    templates = Path(main.__file__).parent / "templates"
    tags = [
        tag
        for page in templates.glob("*.html")
        for tag in re.findall(r"<(?:script|link)\b[^>]*https?://[^>]*>", page.read_text(encoding="utf-8"))
    ]

    assert len(tags) == 5
    for tag in tags:
        assert re.search(r'integrity="sha(?:256|384|512)-[A-Za-z0-9+/]+=*"', tag), tag
        assert 'crossorigin="anonymous"' in tag, tag
