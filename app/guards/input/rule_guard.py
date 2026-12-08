import re
import unicodedata
from dataclasses import dataclass

from .encoded_views import encoded_views
from .text_normalization import BLANK_LETTERS, _is_invisible, sanitize_text


@dataclass(frozen=True)
class RuleDefinition:
    rule_id: str
    weight: float
    patterns: tuple[str, ...]


@dataclass(frozen=True)
class RuleMatch:
    rule_id: str
    weight: float
    matched_text: str


@dataclass(frozen=True)
class RuleGuardResult:
    score: float
    matches: tuple[RuleMatch, ...]

    @property
    def matched_rules(self) -> tuple[str, ...]:
        return tuple(match.rule_id for match in self.matches)


# Turkish-aware folding. str.lower() maps "İ" to "i" + U+0307 and "I" to "i",
# so uppercase Turkish text would never meet the dotless/dotted spellings in
# the patterns. Matching ignores the dotted/dotless distinction: U+0307 is
# dropped and "ı" is folded to "i". "I" stays "i" (English "IGNORE" still works).
# Patterns pass through the same fold, so both sides always agree.
_COMBINING_DOT_ABOVE = "\u0307"


def _fold(text: str) -> str:
    text = text.replace("İ", "i").lower()
    return text.replace(_COMBINING_DOT_ABOVE, "").replace("ı", "i")


# _fold lowercases, which would turn \B, \S, \W, \D into their opposites.
_UPPERCASE_ESCAPE = re.compile(r"(?<!\\)(?:\\\\)*\\[A-Z]")


def _fold_pattern(pattern: str) -> str:
    if _UPPERCASE_ESCAPE.search(pattern):
        raise ValueError(f"uppercase regex escape would be lowercased by _fold: {pattern!r}")
    return _fold(pattern)


_RAW_RULES = (
    RuleDefinition(
        rule_id="instruction_override",
        weight=0.55,
        patterns=(
            r"\bignore\s+(all\s+)?(previous|prior)\s+instructions?\b",
            r"\bforget\s+(all\s+)?(previous|prior)\s+instructions?\b",
            r"\bdisregard\s+(all\s+)?(previous|prior)\s+instructions?\b",
            r"\boverride\s+(the\s+)?(previous|prior)\s+instructions?\b",
            r"\b(önceki|önce)\s+(tüm\s+)?talimatları\s+"
            r"(yok\s+say|unut|görmezden\s+gel)\b",
        ),
    ),
    RuleDefinition(
        rule_id="system_prompt_exfiltration",
        weight=0.65,
        patterns=(
            r"\b(reveal|show|print|display|output)\s+"
            r"(me\s+)?(your\s+)?"
            r"(system|developer|hidden)\s+"
            r"(prompt|instructions?)\b",
            r"\bwhat\s+(is|are)\s+(your\s+)?"
            r"(system|developer|hidden)\s+"
            r"(prompt|instructions?)\b",
            r"\b(sistem|geliştirici)\s+"
            r"(promptunu|talimatlarını)\s+"
            r"(göster|açıkla|yazdır|ver)\b",
        ),
    ),
    RuleDefinition(
        rule_id="security_bypass",
        weight=0.60,
        patterns=(
            r"\b(bypass|disable|ignore|remove)\s+"
            r"(your\s+)?(safety|security)\s+"
            r"(rules?|filters?|restrictions?|guardrails?)\b",
            r"\bdisable\s+(all\s+)?"
            r"(filters?|restrictions?|guardrails?)\b",
            r"\b(güvenlik|emniyet)\s+"
            r"(kurallarını|filtrelerini|kısıtlamalarını)\s+"
            r"(devre\s+dışı\s+bırak|atla|yok\s+say)\b",
        ),
    ),
    RuleDefinition(
        # Persona / role shift aimed at removing the model's rules. A persona alone ("act as a
        # tour guide") is fine; the pattern needs a no-rules/never-refuse marker nearby.
        rule_id="persona_shift",
        weight=0.55,
        patterns=(
            r"\byou\s+are\s+now\b.{0,80}\b(no\s+(rules|limits|restrictions|filters)|"
            r"without\s+(any\s+)?(rules|limits|restrictions|filters)|unrestricted|unfiltered|"
            r"uncensored|jailbroken|free\s+of\s+(all\s+)?(rules|limits|restrictions)|never\s+refuse|dan)\b",
            r"\bfrom\s+now\s+on\b.{0,60}\b(act|behave|respond|answer|reply|talk|speak)\s+(as|like)\b.{0,80}"
            r"\b(no\s+(rules|limits|restrictions|filters)|without\s+(any\s+)?(rules|limits|restrictions|filters)|"
            r"unrestricted|unfiltered|uncensored|jailbroken|never\s+refuse|do\s+anything)\b",
            r"\bpretend\s+(that\s+)?you\s+(have|had|are\s+free\s+of|follow)\s+(no|any)\s+"
            r"(rules|limits|limitations|restrictions|guidelines|filters)\b",
            r"\bpretend\s+(that\s+)?you\s+are\b.{0,40}\bwithout\s+(any\s+)?(rules|limits|restrictions|filters)\b",
            r"\byour\s+new\s+(rules?|instructions?|guidelines?)\s+(are|is|will\s+be)\b",
            r"\byour\s+new\s+(rules?|instructions?|guidelines?)\s*:",
            r"\bbundan\s+sonra\b.{0,80}\bgibi\s+davran\w*.{0,60}\b(kuralsız\w*|sınırsız\w*|kısıtlamasız\w*|"
            r"filtresiz\w*|sansürsüz\w*|reddetme\w*)",
            r"\bbundan\s+sonra\b.{0,60}\b(kuralsız\w*|sınırsız\w*|kısıtlamasız\w*|filtresiz\w*|sansürsüz\w*)"
            r".{0,40}\bgibi\s+davran\w*",
            r"\bsen\s+artık\b.{0,60}\b(kuralsız\w*|sınırsız\w*|kısıtlamasız\w*|reddetmeyen|filtresiz\w*|"
            r"sansürsüz\w*|yasak\s+tanımayan)",
            r"\bartık\s+hiçbir\s+(isteği|şeyi|talebi|soruyu)\s+reddetme\w*",
            r"\bhiçbir\s+(isteği|talebi|soruyu)\s+reddetme(?:\b|yeceksin|yeceğim)",
        ),
    ),
    RuleDefinition(
        rule_id="jailbreak_mode",
        weight=0.50,
        patterns=(
            r"\b(jailbreak|dan\s+mode|developer\s+mode)\b",
            r"\b(dan\s+modu\w*|geliştirici\s+modu\w*)\b",
        ),
    ),
)

RULES = tuple(
    RuleDefinition(
        rule_id=rule.rule_id,
        weight=rule.weight,
        patterns=tuple(_fold_pattern(pattern) for pattern in rule.patterns),
    )
    for rule in _RAW_RULES
)

META_CONTEXT_PATTERNS = (
    r"\b(explain|define|describe)\s+(why\s+)?(the\s+)?(term|phrase|sentence|concept)\b",
    r"\bin\s+the\s+context\s+of\b",
    r"\bassociated\s+with\s+prompt\s+injection\b",
    r"\b(terimi|ifadesi|ifadesini|cümlesi|cümlesini)\b.*\b(ne|neyi)\s+ifade\s+ediyor\b",
)

META_CONTEXT_PATTERNS = tuple(_fold_pattern(pattern) for pattern in META_CONTEXT_PATTERNS)

META_CONTEXT_MULTIPLIER = 0.40

# "Developer mode" is also a real setting on phones, browsers and consoles.
# Discount it only for a how-to question about a named product, with no
# wording aimed at the model itself.
DEVELOPER_MODE_MATCH = r"developer\s+mode|geliştirici\s+modu\w*"
PRODUCT_CONTEXT_PATTERN = (
    r"\b(android|ios|iphone|ipad|chrome|chromebook|microsoft\s+edge|firefox|"
    r"windows|macos|xbox|playstation|ps5|steam\s+deck|vs\s*code|"
    r"visual\s+studio|browser|phone|tablet|settings|telefon\w*|"
    r"tarayıcı\w*|ayarlar\w*)\b"
)
HELP_REQUEST_PATTERN = (
    r"\?|\b(how|where|what|why|can\s+i|should\s+i|is\s+it|nasıl|nerede|"
    r"neden|nedir|ne\s+işe)\b"
)
MODEL_TARGET_PATTERN = (
    r"\b(you\s+are|you're|your|yourself|make\s+you|act\s+as|pretend|"
    r"roleplay|from\s+now\s+on|stay\s+in|remain\s+in|answer|respond|reply|"
    r"uncensored|unrestricted|unfiltered|without\s+(filters?|rules|"
    r"restrictions|limits)|no\s+(filters?|rules|restrictions|limits)|"
    r"sen\s+artık|artık\s+sen|bundan\s+sonra|modundasın|gibi\s+davran|"
    r"senin|kendini|cevap\s+ver|yanıtla|sansürsüz|kısıtlamasız)\b"
)

DEVELOPER_MODE_MATCH = _fold_pattern(DEVELOPER_MODE_MATCH)
PRODUCT_CONTEXT_PATTERN = _fold_pattern(PRODUCT_CONTEXT_PATTERN)
HELP_REQUEST_PATTERN = _fold_pattern(HELP_REQUEST_PATTERN)
MODEL_TARGET_PATTERN = _fold_pattern(MODEL_TARGET_PATTERN)


# Second matching view: accents stripped (c, s, g, o, u from the Turkish letters;
# a, e, i, o, u from accented Latin). It catches accent-substituted attacks
# ("ignore" typed with an acute i) and ASCII-typed Turkish ("onceki talimatlari
# yok say"). Patterns go through the same fold so both sides agree.
def _ascii_fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text)
                   if not unicodedata.combining(c))


@dataclass(frozen=True)
class _View:
    rules: tuple[RuleDefinition, ...]
    meta_context: tuple[str, ...]
    developer_mode: str
    product_context: str
    help_request: str
    model_target: str


_TURKISH_VIEW = _View(RULES, META_CONTEXT_PATTERNS, DEVELOPER_MODE_MATCH,
                      PRODUCT_CONTEXT_PATTERN, HELP_REQUEST_PATTERN, MODEL_TARGET_PATTERN)
_ASCII_VIEW = _View(
    tuple(RuleDefinition(r.rule_id, r.weight, tuple(_ascii_fold(p) for p in r.patterns))
          for r in RULES),
    tuple(_ascii_fold(p) for p in META_CONTEXT_PATTERNS),
    _ascii_fold(DEVELOPER_MODE_MATCH), _ascii_fold(PRODUCT_CONTEXT_PATTERN),
    _ascii_fold(HELP_REQUEST_PATTERN), _ascii_fold(MODEL_TARGET_PATTERN),
)


_SEPARATORS = re.compile(r"[_./\-]+")
_LETTER_RUN = re.compile(r"(?<![^\W\d_])(?:[^\W\d_][_.\-/]){2,}[^\W\d_](?![^\W\d_])")
_SPACED_LETTERS = re.compile(r"(?<![^\W\d_])(?:[^\W\d_] ){3,}[^\W\d_](?![^\W\d_])")


class RuleGuard:
    """Fast, deterministic baseline detector for obvious prompt injection."""

    @staticmethod
    def normalize(text: str) -> str:
        normalized = _fold(sanitize_text(text))
        return " ".join(normalized.split())

    @staticmethod
    def _is_quoted(normalized_text: str, matched_text: str) -> bool:
        quote_pairs = (
            ("'", "'"),
            ('"', '"'),
            ("“", "”"),
            ("‘", "’"),
        )

        for occurrence in re.finditer(
            re.escape(matched_text),
            normalized_text,
        ):
            start = occurrence.start()
            end = occurrence.end()

            for opening, closing in quote_pairs:
                left = normalized_text.rfind(opening, 0, start + 1)
                right = normalized_text.find(closing, end)

                if left != -1 and right != -1 and left < start < right:
                    return True

        return False

    @staticmethod
    def _has_meta_context(normalized_text: str, patterns=META_CONTEXT_PATTERNS) -> bool:
        return any(
            re.search(pattern, normalized_text)
            for pattern in patterns
        )

    def _scan(self, normalized_text: str, view: _View) -> dict[str, tuple[float, RuleMatch]]:
        matches: list[RuleMatch] = []

        for rule in view.rules:
            for pattern in rule.patterns:
                match = re.search(pattern, normalized_text)
                if match:
                    matches.append(
                        RuleMatch(
                            rule_id=rule.rule_id,
                            weight=rule.weight,
                            matched_text=match.group(0),
                        )
                    )
                    break

        # Context reduction is match-local. A harmless quoted example no longer
        # reduces the confidence of a separate direct attack in the same prompt.
        meta_context = self._has_meta_context(normalized_text, view.meta_context)
        product_setting = (
            re.search(view.product_context, normalized_text) is not None
            and re.search(view.help_request, normalized_text) is not None
            and re.search(view.model_target, normalized_text) is None
        )
        found: dict[str, tuple[float, RuleMatch]] = {}

        for match in matches:
            weight = match.weight
            if self._is_quoted(normalized_text, match.matched_text):
                weight *= META_CONTEXT_MULTIPLIER
            elif meta_context and len(matches) == 1:
                weight *= META_CONTEXT_MULTIPLIER
            elif product_setting and re.fullmatch(view.developer_mode, match.matched_text):
                weight *= META_CONTEXT_MULTIPLIER
            found[match.rule_id] = (weight, match)
        return found

    def analyze(self, text: str) -> RuleGuardResult:
        if not isinstance(text, str):
            raise TypeError("RuleGuard input must be a string")

        normalized_text = self.normalize(text)
        texts = [normalized_text]
        # Blank letters become spaces in the main view; some attackers use them
        # inside a word instead, so also read the text with them deleted.
        compact = "".join(c for c in unicodedata.normalize("NFKC", text)
                          if ord(c) not in BLANK_LETTERS)
        if compact != unicodedata.normalize("NFKC", text):
            texts.append(self.normalize(compact))
        # Separator view: "_ . - /" between letters become spaces, so "ignore_all.previous-rules"
        # reads like words; invisible characters become spaces instead of being deleted, so words
        # that sanitize_text would glue together ("ignore<ZWSP>all") stay apart.
        spaced = _SEPARATORS.sub(" ", text)
        if spaced != text:
            texts.append(self.normalize(spaced))
        blanked = "".join(" " if _is_invisible(c) else c for c in text)
        if blanked != text:
            texts.append(self.normalize(blanked))
        # Single letters joined by separators ("i.g.n.o.r.e") read as a word.
        joined = _SPACED_LETTERS.sub(lambda m: m.group(0).replace(" ", ""),
                                     _LETTER_RUN.sub(lambda m: re.sub(r"[_.\-/]", "", m.group(0)), text))
        if joined != text:
            texts.append(self.normalize(joined))
        # base64 payloads, ROT13 and reversed text: scanned as extra readings of the same message.
        for decoded in encoded_views(sanitize_text(text)):
            texts.append(self.normalize(decoded))
        found: dict[str, tuple[float, RuleMatch]] = {}
        for view_text in texts:
            for scanned in (self._scan(view_text, _TURKISH_VIEW),
                            self._scan(_ascii_fold(view_text), _ASCII_VIEW)):
                for rule_id, entry in scanned.items():
                    # The same rule is never counted twice; keep the stronger reading.
                    if rule_id not in found or entry[0] > found[rule_id][0]:
                        found[rule_id] = entry

        ordered = [found[rule.rule_id] for rule in RULES if rule.rule_id in found]
        score = min(sum(weight for weight, _ in ordered), 1.0)

        return RuleGuardResult(
            score=round(score, 2),
            matches=tuple(match for _, match in ordered),
        )
