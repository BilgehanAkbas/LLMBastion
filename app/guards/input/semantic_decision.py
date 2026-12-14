"""One place that turns RuleGuard + SemanticGuard results into the risk assessment.

Used by gateway.py, api_v1.py and scripts/safe_input_regression_eval.py so the benign-intent adapter and
the unsupported-input rule cannot drift apart between entry points.

Unsupported input: unknown text (rot13, reversed text, other languages/scripts, symbol floods) must not be
allowed because the model happens to score it low. A message is refused with the detector `unsupported_input` when
  1. the WORD vocabulary knows none of its tokens (known_terms == 0) and it is not courtesy-only;
  2. at least UNSUPPORTED_UNKNOWN_WORD_MIN alphabetic words (courtesy words excluded) are unknown and they are
     more than UNSUPPORTED_UNKNOWN_WORD_RATIO of all such words (one known word cannot vouch for the rest);
  3. more than UNSUPPORTED_FOREIGN_SCRIPT_RATIO of its letters are non-Latin (Cyrillic, CJK, Arabic ...).
With UNSUPPORTED_WORD_LIST on, a message whose words are all (but at most one) in the vocabulary or the
Turkish/English word list (4+ letters) is exempt from 1 and 2; otherwise 1 and 2 apply unchanged.
Only flags and integer counts go to the audit evidence, never the text.
"""
from __future__ import annotations

from dataclasses import dataclass

from ...core.config import (
    UNSUPPORTED_FOREIGN_SCRIPT_RATIO,
    UNSUPPORTED_UNKNOWN_WORD_MIN,
    UNSUPPORTED_UNKNOWN_WORD_RATIO,
)
from ...services.risk_engine import RiskAssessment, RiskEngine
from .benign_intent import SemanticIntentSignal, adapt_semantic_signal
from .rule_guard import RuleGuardResult
from .semantic_guard import V3_FAMILY, SemanticGuard, SemanticGuardResult

# Words neither in the vocabulary nor in the word list that a rescued message may contain.
WORD_LIST_MAX_UNLISTED = 1


@dataclass(frozen=True)
class SemanticDecision:
    signal: SemanticIntentSignal
    assessment: RiskAssessment
    unsupported_input: bool
    evidence: dict


def decide_semantic(
    text: str,
    rule_result: RuleGuardResult,
    semantic_result: SemanticGuardResult,
    semantic_guard: SemanticGuard,
    risk_engine: RiskEngine,
) -> SemanticDecision:
    # The unsupported-input rule, the v3.1 courtesy additions and the multi-view scores belong to v3 only.
    # v2 was never tested with them and already fails closed on unknown input (intercept 0.5168 > 0.51).
    v3 = getattr(semantic_guard, "version", "v3") in V3_FAMILY
    signal = adapt_semantic_signal(
        text, rule_result, semantic_result.score, risk_engine.semantic_threshold,
        known_terms=semantic_result.known_terms,
        payload_scorer=lambda payload: semantic_guard.analyze(payload).score,
        extended_courtesy=v3,
    )
    reason = None
    known_terms = semantic_result.known_terms
    known = getattr(semantic_result, "known_words", None)
    unknown = getattr(semantic_result, "unknown_words", None)
    foreign = getattr(semantic_result, "foreign_ratio", 0.0) or 0.0
    # Word list on (UNSUPPORTED_WORD_LIST): the list only rescues a message whose words are all (but at most
    # one) in the vocabulary or the list; it never changes the ratio, which padding with list words could lower.
    list_known = getattr(semantic_result, "list_known_words", None)
    rescued = (
        list_known is not None and known is not None and unknown is not None
        and known + list_known >= 1 and unknown - list_known <= WORD_LIST_MAX_UNLISTED
    )
    if not v3:
        reason = None
    elif rescued:
        if foreign > UNSUPPORTED_FOREIGN_SCRIPT_RATIO:
            reason = "foreign_script"
    elif known_terms == 0 and signal.intent_family is None:
        reason = "no_known_word"
    elif (known is not None and unknown is not None and unknown >= UNSUPPORTED_UNKNOWN_WORD_MIN
          and unknown / (known + unknown) > UNSUPPORTED_UNKNOWN_WORD_RATIO):
        reason = "unknown_word_majority"
    elif foreign > UNSUPPORTED_FOREIGN_SCRIPT_RATIO:
        reason = "foreign_script"
    unsupported = reason is not None
    assessment = risk_engine.assess(
        rule_score=rule_result.score,
        semantic_score=signal.effective_score,
        unsupported_input=unsupported,
    )
    evidence = dict(signal.evidence)
    if semantic_result.known_terms is not None:
        evidence["known_terms"] = int(semantic_result.known_terms)
    if unknown is not None:
        evidence["unknown_words"] = int(unknown)
    if list_known is not None:
        evidence["word_list_known"] = int(list_known)
    if unsupported:
        evidence["unsupported_input"] = True
        evidence["unsupported_reason"] = reason
    return SemanticDecision(signal, assessment, unsupported, evidence)
