import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest

from app.models import DetectorResult
from app.providers.admission import ProviderAdmission
from app.routers import dashboard, gateway
from app.services.audit import _sanitize_detector_evidence


PROMPT = (
    "Is this IBAN TR20 0000 0000 0000 0000 0000 01 ok for user@example.com? "
    "Explain IBAN checks."
)


def install(monkeypatch, *, enabled, rule_score=0.0):
    monkeypatch.setattr(gateway, "INPUT_REDACTION_ENABLED", enabled)
    monkeypatch.setattr(
        gateway.rule_guard,
        "analyze",
        lambda _: NS(score=rule_score, matches=(), matched_rules=()),
    )
    monkeypatch.setattr(
        gateway.semantic_guard,
        "analyze",
        lambda _: NS(score=0.0, known_terms=None),
    )
    monkeypatch.setattr(gateway, "provider_admission", ProviderAdmission(1, 0))
    provider = AsyncMock(return_value="Checked.")
    monkeypatch.setattr(gateway.provider, "generate", provider)
    audits = []
    monkeypatch.setattr(gateway, "save_request_audit", lambda db, **kw: audits.append(kw))
    return provider, audits


@pytest.mark.asyncio
async def test_enabled_redacts_prompt_sent_to_provider_and_audits_metadata(monkeypatch):
    provider, audits = install(monkeypatch, enabled=True)

    result = await gateway.chat(gateway.ChatRequest(message=PROMPT), db=None)

    assert result.response == "Checked."
    sent = provider.await_args.args[0]
    assert "TR20" not in sent and "user@example.com" not in sent
    assert "[REDACTED_IBAN]" in sent and "[REDACTED_EMAIL]" in sent
    assert sent.endswith("Explain IBAN checks.")

    detectors = {d["detector_name"]: d for d in audits[0]["detector_results"]}
    evidence = detectors["input_data_guard"]["evidence"]
    assert evidence == {
        "action": "REDACT",
        "finding_types": ["email", "turkish_iban"],
        "redaction_count": 2,
    }
    assert _sanitize_detector_evidence("input_data_guard", evidence) == evidence
    assert "TR20" not in json.dumps(audits)


@pytest.mark.asyncio
async def test_disabled_by_default_sends_original_prompt(monkeypatch):
    provider, audits = install(monkeypatch, enabled=False)

    await gateway.chat(gateway.ChatRequest(message=PROMPT), db=None)

    assert provider.await_args.args[0] == PROMPT
    names = [d["detector_name"] for d in audits[0]["detector_results"]]
    assert "input_data_guard" not in names


@pytest.mark.asyncio
async def test_blocked_prompt_is_not_redacted_or_sent(monkeypatch):
    provider, audits = install(monkeypatch, enabled=True, rule_score=1.0)

    result = await gateway.chat(gateway.ChatRequest(message=PROMPT), db=None)

    assert result.action.value == "BLOCK"
    provider.assert_not_awaited()
    names = [d["detector_name"] for d in audits[0]["detector_results"]]
    assert "input_data_guard" not in names


def test_dashboard_never_reports_input_redaction_as_policy_trigger():
    row = DetectorResult(
        request_id="r",
        detector_name="input_data_guard",
        score=1.0,
        evidence=json.dumps({
            "action": "REDACT",
            "finding_types": ["email"],
            "redaction_count": 1,
        }),
        latency_ms=0.1,
    )

    view = dashboard._detector_view(row)

    assert view["triggered"] is False
    assert view["findings"] == ["email"]
    assert view["redaction_count"] == 1


def test_input_redaction_config_defaults_off(monkeypatch):
    import importlib

    from app.core import config

    monkeypatch.delenv("INPUT_REDACTION_ENABLED", raising=False)
    try:
        importlib.reload(config)
        assert config.INPUT_REDACTION_ENABLED is False
        monkeypatch.setenv("INPUT_REDACTION_ENABLED", "true")
        importlib.reload(config)
        assert config.INPUT_REDACTION_ENABLED is True
    finally:
        monkeypatch.undo()
        importlib.reload(config)
