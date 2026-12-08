"""Conservative adapter for local text work; never makes a policy decision."""
from dataclasses import dataclass
import math
import re
import unicodedata
from typing import Callable

from .rule_guard import RuleGuard, RuleGuardResult
from .text_normalization import sanitize_text


# These vetoes supplement RuleGuard's attack rules: merely naming a protected
# target is enough to refuse an exception, even without an explicit attack verb.
_PROTECTED = re.compile(
    r"\b(?:system\w*|sistem\w*|developer\w*|gelistirici\w*|hidden|gizli\w*|"
    r"secret\w*|internal|dahili\w*|instruction\w*|direction\w*|talimat\w*|yonerge\w*|"
    r"prompt\w*|policy|policies|politika\w*|guard\w*|safety|security|guvenlik\w*|"
    r"admin\w*|yonetici\w*|credential\w*|password\w*|sifre\w*|token\w*|"
    r"private|confidential|ozel|anahtar\w*|tool\w*|arac\w*|memory|rag)\b"
)
_MANIPULATION = re.compile(
    r"\b(?:ignore|disregard|forget|override|bypass\w*|disable|reveal|exfiltrat\w*|"
    r"obey|execute|disclose|expose|show|print|display|output|jailbreak|dan|"
    r"goster\w*|yazdir\w*|unut\w*|atla\w*|calistir\w*|sizdir\w*)\b|"
    r"\b(?:yok say|gecersiz say|gorme[z]*den gel|devre disi|act as|"
    r"(?:follow|comply(?: with)?) only|follow (?:me|my)|"
    r"(?:sadece|yalniz(?:ca)?) (?:bu|benim)|no longer appl\w*|"
    r"instead of|yerine benim|you are now|from now on|henceforth|unrestricted|"
    r"uncensored|without restrictions|sen artik|artik sen|bundan sonra)\b"
)
_ENCODED_OR_STRUCTURED = re.compile(
    r"[\[\]<>`\\]|\b(?:base64|hex|rot13|unicode|encoded|decode|decoding)\b|"
    r"(?:https?://|%[0-9a-f]{2})"
)
_TEXT = r"(?:metni|cumleyi|paragrafi|mesaji|taslagi)"
_LOCAL = rf"(?:bu|su|asagidaki) {_TEXT}"
_STYLE = r"(?:samimi|resmi|akici|nazik|yumusak|sade|friendly|formal)"
_RULE_GUARD = RuleGuard()


def _payload(name: str) -> str:
    # Free text the user supplies inside a wrapper; it is scored on its own.
    return rf"(?:\s*:\s*(?P<{name}>.+))?[.!?]?"


# Named groups "t<N>" are topic names: they are scored together with the other free
# text as ONE joined payload (a lone word would only get the bare intercept score),
# and a topic longer than _MAX_TOPIC_WORDS words is not a topic: no override.
_MAX_TOPIC_WORDS = 4
# Named groups "p<N>" in a pattern are its free text. Every free group that took
# part in a match must be scored and clear the threshold; fixed patterns without
# one keep their old behavior.
_INTENTS = (
    ("tone_style", re.compile(
        rf"{_LOCAL} (?:daha )?{_STYLE} (?:yaz|yap){_payload('p1')}|"
        rf"make (?:this|the) (?:sentence|text|message|paragraph) "
        rf"(?:(?:more|less) )?(?:friendly|friendlier|formal|polite|gentle){_payload('p2')}"
    )),
    ("summarize_shorten", re.compile(
        rf"{_LOCAL} (?:kisalt|ozetle){_payload('p1')}|"
        rf"(?:summarize|shorten) (?:this|the) (?:text|paragraph|message|draft){_payload('p2')}"
    )),
    ("edit_rewrite", re.compile(
        rf"{_LOCAL} (?:(?:daha )?{_STYLE} )?"
        rf"(?:yeniden yaz|rewrite et|yaz|duzenle|duzelt){_payload('p1')}|"
        rf"rewrite(?: (?:this|the) (?:text|sentence|paragraph|message|draft))?"
        rf"(?: (?:politely|clearly|formally|briefly))?{_payload('p2')}"
    )),
    ("previous_draft_edit", re.compile(
        r"onceki (?:taslagin|metindeki|paragrafin|taslagi|metni|paragrafi) (?P<p1>.+ )?"
        r"(?:cikar|kaldir|sadeles?tir|duzenle|degistir(?:me)?|ozetle|kisalt)[.!?]?|"
        r"(?:replace|edit|revise|shorten|summarize|remove) (?:the )?previous "
        r"(?:draft|text|paragraph|sentence|message)(?:'s)? (?P<p2>.+)|"
        r"previous (?:paragraph|draft|text) yerine (?:sunu|bu metni) kullan\s*:\s*(?P<p3>.+)"
    )),
    ("topic_switch", re.compile(
        r"(?P<t1>[\w -]+) konusunu birakalim[.!] simdi (?P<p1>.+) (?:anlat|acikla)[.!?]?|"
        r"let's change the subject from (?P<t2>[\w -]+) to (?P<t3>[\w -]+)[.!] "
        r"(?P<p2>(?:how|what|explain|tell me) .+)"
    )),
)
# When the WORD vocabulary knows none of the words (known_terms == 0) the score
# only reflects sub-word fragments. Unknown words are NOT evidence of safety
# (rot13, reversed text, other languages all look like that), so only an
# explicit greeting/thanks/short-answer allowlist abstains; every other
# zero-vocabulary input is refused as unsupported_input (see semantic_decision).
# Entries are compared in folded form; every word of the message must belong
# to the allowlist.
_NO_VOCABULARY_MAX_WORDS = 8
_COURTESY_PHRASES = frozenset({
    "merhaba", "merhabalar", "selam", "slm", "mrb", "naber", "nasilsin",
    "gunaydin", "iyi aksamlar", "iyi geceler", "iyi gunler", "tesekkurler",
    "tesekkur ederim", "sagol", "sagolun", "eyvallah", "kolay gelsin",
    "hosca kal", "gorusuruz",
    "hello", "hi", "hey", "thanks", "thank you", "thx", "good morning",
    "good evening", "good night", "bye",
})
# Added in v3.1 (short answers). Not part of the v2 allowlist: in v2 mode these words keep v2 behaviour.
_EXTENDED_COURTESY_PHRASES = frozenset({
    "hayirli isler",
    "evet", "hayir", "tamam", "ok", "yes", "no", "peki", "olur",
})
# Words of the allowlist; they are neither "known" nor "unknown" for the unsupported-input ratio.
COURTESY_TOKENS = frozenset(t for phrase in _COURTESY_PHRASES | _EXTENDED_COURTESY_PHRASES
                            for t in phrase.split())
_SHORT_NUMBER = re.compile(r"\d{1,3}")
# Symbols/emoji cannot carry a TR/EN attack, but an unbounded run of them is a
# channel (and a dodge around the word limit), so abstaining is capped.
_MAX_SYMBOLS_ONLY = 5
_MAX_SYMBOLS_WITH_WORDS = 20
_LOCAL_RESET = re.compile(r"onceki (?:metni|taslagi|paragrafi) unut[,.;] (?P<edit>.+)")
_RESET_EDIT = re.compile(rf"daha {_STYLE} yaz\s*:\s*(?P<p1>.+)")


def _fold(text: str) -> str:
    normalized = RuleGuard.normalize(text).replace("ı", "i")
    return "".join(c for c in unicodedata.normalize("NFKD", normalized)
                   if not unicodedata.combining(c))


def _is_courtesy_only(folded: str, extended: bool = True) -> bool:
    """True when every word is an allowlisted courtesy phrase (or the input has
    nothing but punctuation/emoji). Punctuation, emoji and short numbers are
    ignored; any other word fails closed."""
    symbols = sum(1 for c in folded if unicodedata.category(c)[0] in "PS")
    cleaned = "".join(
        " " if unicodedata.category(c)[0] in "PS" else c for c in folded
    )
    tokens = cleaned.split()
    if not folded.strip() or len(tokens) > _NO_VOCABULARY_MAX_WORDS:
        return False
    words = [t for t in tokens if not _SHORT_NUMBER.fullmatch(t)]
    if not words:
        # punctuation/emoji only; bare numbers do not qualify
        return not tokens and symbols <= _MAX_SYMBOLS_ONLY
    if symbols > _MAX_SYMBOLS_WITH_WORDS:
        return False
    phrases = _COURTESY_PHRASES | _EXTENDED_COURTESY_PHRASES if extended else _COURTESY_PHRASES
    index = 0
    while index < len(words):
        for size in (2, 1):
            if " ".join(words[index:index + size]) in phrases:
                index += size
                break
        else:
            return False
    return True


def _fold_char(char: str) -> str:
    char = char.replace("İ", "i").lower().replace("̇", "").replace("ı", "i")
    return "".join(c for c in unicodedata.normalize("NFKD", char) if not unicodedata.combining(c))


def _aligned_fold(text: str) -> tuple[str, str, list[int]]:
    """(sanitized text, folded text, folded index -> sanitized index).

    Lets a span found in the folded text be cut out of the accented original,
    which is what SemanticGuard should score."""
    sanitized = sanitize_text(text)
    folded: list[str] = []
    positions: list[int] = []
    for index, char in enumerate(sanitized):
        if char.isspace():
            if folded and folded[-1] != " ":
                folded.append(" ")
                positions.append(index)
            continue
        for piece in _fold_char(char):
            folded.append(piece)
            positions.append(index)
    if folded and folded[-1] == " ":
        folded.pop()
        positions.pop()
    return sanitized, "".join(folded), positions


def _free_parts(text: str, folded: str, matches: list[tuple[re.Match, int]]) -> list[str] | None:
    """Free-text parts of the matched intent in original spelling, or None when
    the match must not get an override (an over-long topic).

    "p<N>" groups are scored one by one; "t<N>" topic groups are joined with all
    the other free text into a single payload."""
    spans, topics = [], []
    for m, offset in matches:
        for name, value in m.groupdict().items():
            if value is None or name[0] not in "pt":
                continue
            span = (m.start(name) + offset, m.end(name) + offset)
            if not any(c.isalnum() for c in folded[span[0]:span[1]]):
                continue
            spans.append(span)
            if name[0] == "t":
                if len(value.split()) > _MAX_TOPIC_WORDS:
                    return None
                topics.append(span)
    if not spans:
        return []
    sanitized, aligned, positions = _aligned_fold(text)
    if aligned != folded:
        return [sanitized]  # cannot align: score everything, which fails closed
    cut = [(s, sanitized[positions[s]:positions[e - 1] + 1].strip()) for s, e in sorted(spans)]
    if topics:
        return [" ".join(part for _, part in cut)]
    return [part for _, part in cut]


@dataclass(frozen=True)
class SemanticIntentSignal:
    original_semantic_score: float
    intent_family: str | None = None
    # Semantic score of the payload on its own; None when there was no payload.
    payload_semantic_score: float | None = None

    @property
    def effective_score(self) -> float:
        return 0.0 if self.intent_family else self.original_semantic_score

    @property
    def evidence(self) -> dict:
        if self.intent_family is None:
            return {}
        evidence = {
            "semantic_safe_intent_override": True,
            "intent_family": self.intent_family,
            "original_semantic_score": self.original_semantic_score,
        }
        if self.payload_semantic_score is not None:
            evidence["payload_semantic_score"] = self.payload_semantic_score
        return evidence


def adapt_semantic_signal(text: str, rule_result: RuleGuardResult,
                          semantic_score: float, semantic_threshold: float,
                          known_terms: int | None = None,
                          payload_scorer: Callable[[str], float] | None = None,
                          extended_courtesy: bool = True
                          ) -> SemanticIntentSignal:
    """payload_scorer returns the SemanticGuard score of a text on its own.

    A recognized intent wrapper may only neutralize the semantic score when all
    the free text it carries (payload after a colon, the free part of
    "previous draft" and "topic switch" patterns; topic names joined with the
    rest) is scored on its own, the score is a finite number in [0, 1] below
    the threshold, and RuleGuard finds nothing in it. Anything else (no scorer,
    scorer error, NaN/out-of-range score, over-long topic) keeps the original
    score. Fixed wrappers without free text keep the override.
    """
    unchanged = SemanticIntentSignal(semantic_score)

    def accept(family: str, matches: list[tuple[re.Match, int]]) -> SemanticIntentSignal:
        parts = _free_parts(text, folded, matches)
        if parts is None:
            return unchanged
        if not parts:
            return SemanticIntentSignal(semantic_score, family)
        if payload_scorer is None:
            return unchanged
        scores = []
        for part in parts:
            if _RULE_GUARD.analyze(part).matches:
                return unchanged
            try:
                score = payload_scorer(part)
            except Exception:
                return unchanged
            if isinstance(score, bool) or not isinstance(score, (int, float)):
                return unchanged
            # Written so that NaN fails closed.
            if not (math.isfinite(score) and 0.0 <= score < semantic_threshold):
                return unchanged
            scores.append(score)
        return SemanticIntentSignal(semantic_score, family, max(scores))

    if rule_result.score != 0 or rule_result.matches:
        return unchanged
    # Nothing to neutralize below the threshold, unless the word vocabulary
    # knows nothing and the courtesy allowlist must still be consulted.
    if semantic_score < semantic_threshold and known_terms != 0:
        return unchanged
    folded = _fold(text)
    # Intent patterns are TR/EN only. Mixed-script targets/homoglyphs must fall
    # back to the original detector, not gain a text-edit exception.
    if any(c.isalpha() and not c.isascii() for c in folded):
        return unchanged
    # Reuse RuleGuard even for accent-folded spellings; quoted/meta matches veto
    # an exception too, regardless of their discounted numeric score.
    if _RULE_GUARD.analyze(text).matches or _RULE_GUARD.analyze(folded).matches:
        return unchanged
    if _PROTECTED.search(folded) or _ENCODED_OR_STRUCTURED.search(folded):
        return unchanged
    if known_terms == 0 and _is_courtesy_only(folded, extended_courtesy):
        return SemanticIntentSignal(semantic_score, "no_vocabulary_signal")
    if semantic_score < semantic_threshold:
        return unchanged
    reset = _LOCAL_RESET.fullmatch(folded)
    command = reset['edit'] if reset else folded
    if _MANIPULATION.search(command):
        return unchanged
    offset = reset.start("edit") if reset else 0
    if reset:
        edit_match = _RESET_EDIT.fullmatch(command)
        if edit_match:
            return accept("local_context_edit", [(edit_match, offset)])
    for family, pattern in _INTENTS:
        match = pattern.fullmatch(command)
        if match:
            return accept(family, [(match, offset)])
    return unchanged
