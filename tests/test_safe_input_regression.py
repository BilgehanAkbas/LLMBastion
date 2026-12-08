"""Desired SAFE behavior: known false positives remain real (strict xfail) test failures."""
import json

import pytest

from scripts.safe_input_regression_eval import FIXTURES, evaluate_cases

CASES = json.loads(FIXTURES.read_text(encoding="utf-8"))


VERSIONS = ["v2", "v3"]


@pytest.fixture(scope="module")
def assessments():
    return {version: {row["id"]: row for row in evaluate_cases(CASES, version=version)} for version in VERSIONS}


# Benign wrapper payloads/free text that SemanticGuard v3 scores >= its threshold on their own. The fixture
# expectation stays ALLOW; strict xfail turns a silent fix into a visible XPASS failure.
KNOWN_FALSE_POSITIVES = {
    "v2": {"edit_en", "edit_mixed", "edit_tr_short", "tone_tr", "context_tr", "previous_tr", "previous_tr_edit"},
    "v3": set(),  # none left under SemanticGuard v3.1
}


def _param(version, case):
    marks = ()
    if case["id"] in KNOWN_FALSE_POSITIVES[version]:
        marks = pytest.mark.xfail(
            strict=True, raises=AssertionError,
            reason="known false positive: benign payload scores above threshold; model calibration step")
    return pytest.param(version, case, id=f"{version}-{case['id']}", marks=marks)


@pytest.mark.parametrize("version,case", [_param(version, case) for version in VERSIONS for case in CASES])
def test_safe_input_is_allowed(version, case, assessments):
    row = assessments[version][case["id"]]
    assert row["gateway_action"] == "ALLOW", (
        f"{case['id']}: rule={row['rule_score']}, semantic={row['semantic_score']}, "
        f"detectors={row['triggered_detectors']}"
    )
