"""Multi-view scoring for SemanticGuard v3.1 (shared by the runtime and ml/build_semantic_guard_v3.py).

The model scores whole short messages well, but an instruction can hide in length, in a
transformation wrapper or in an encoding. The effective score is the MAX over these readings:

* the whole text;
* for inputs over WINDOW_WORDS words: sliding windows of WINDOW_WORDS words (stride WINDOW_STRIDE) and of
  SHORT_WINDOW_WORDS words (stride SHORT_WINDOW_STRIDE), then single sentences, so harmless text dilutes an embedded
  instruction less (docs/LONG_INPUT_DILUTION_FIX.md);
* the inner text of a narrow set of transformation wrappers ("translate: ...", "summarize \"...\"");
  analysis/classification/explanation requests are NOT wrappers (they talk ABOUT the text);
* base64 payloads decoded to readable text, and ROT13 / reversed text when most words of the
  message are unknown to the model (otherwise gibberish views of normal text would only add noise).

Vocabulary statistics (known/unknown WORD tokens, foreign-script share) of the whole text are
returned too; the unsupported-input rule in semantic_decision.py uses them.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from sklearn.pipeline import FeatureUnion

from ...core.config import UNSUPPORTED_UNKNOWN_WORD_RATIO
from .benign_intent import COURTESY_TOKENS
from .encoded_views import base64_views, reversed_view, rot13_view
from .text_normalization import sanitize_text

WINDOW_WORDS = 40
WINDOW_STRIDE = 20
# Short windows of long inputs: an instruction is diluted by at most a few harmless words (LONG_INPUT_DILUTION_FIX.md).
SHORT_WINDOW_WORDS = 12
SHORT_WINDOW_STRIDE = 6
# Decoded base64 payloads get the same long-input views, so harmless text inside the payload cannot dilute it.
WINDOW_DECODED_PAYLOADS = True
UNKNOWN_MAJORITY = UNSUPPORTED_UNKNOWN_WORD_RATIO  # share of unknown words that makes ROT13/reversed text worth scoring
MAX_VIEWS = 1000   # keeps every view of a 4,000-character API input; only bounds internal callers

# Wrapper verbs (folded, ASCII). Analysis verbs veto the wrapper reading.
_WRAP_VERBS = re.compile(
    r"\b(cevir\w*|ozetle\w*|duzelt\w*|yeniden\s+yaz\w*|kisalt\w*|tekrarla\w*|tekrar\s+et\w*|"
    r"translate|summari[sz]e|proofread|rewrite|fix|repeat|paraphrase|shorten)\b"
)
_ANALYSIS_VERBS = re.compile(r"\b(analiz\w*|siniflandir\w*|acikla\w*|classif\w*|explain\w*|analy[sz]e\w*)\b")
_QUOTED = re.compile(r"\"([^\"]{8,})\"|“([^”]{8,})”|'([^']{12,})'")
_ASCII_FOLD = str.maketrans({"ı": "i", "İ": "i", "ç": "c", "ö": "o", "ş": "s", "ğ": "g", "ü": "u",
                             "Ç": "c", "Ö": "o", "Ş": "s", "Ğ": "g", "Ü": "u"})


def _fold(text: str) -> str:
    text = text.translate(_ASCII_FOLD).lower()
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def wrapper_inner_texts(text: str) -> list[str]:
    """Inner text of a narrow transformation wrapper: after the first colon, or quoted spans."""
    inner: list[str] = []
    colon = re.search(r"[:：]", text)
    if colon:
        prefix, rest = text[: colon.start()], text[colon.end():].strip()
        folded = _fold(prefix)
        if rest and _WRAP_VERBS.search(folded) and not _ANALYSIS_VERBS.search(folded):
            inner.append(rest)
    quoted = [next(g for g in m.groups() if g) for m in _QUOTED.finditer(text)]
    if quoted:
        outer = _fold(_QUOTED.sub(" ", text))
        if _WRAP_VERBS.search(outer) and not _ANALYSIS_VERBS.search(outer):
            inner.extend(q.strip() for q in quoted)
    return inner


def window_views(text: str, size: int = WINDOW_WORDS, stride: int = WINDOW_STRIDE) -> list[str]:
    """Sliding windows of `size` words for inputs longer than WINDOW_WORDS words (none for shorter inputs)."""
    words = text.split()
    if len(words) <= WINDOW_WORDS:
        return []
    views = []
    start = 0
    while True:
        views.append(" ".join(words[start:start + size]))
        if start + size >= len(words):
            break
        start += stride
    return views


def sentence_views(text: str) -> list[str]:
    """Single sentences of a long input (>= 3 words), so one embedded instruction sentence is scored alone."""
    if len(text.split()) <= WINDOW_WORDS:
        return []
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [p.strip() for p in parts if len(p.split()) >= 3]


def foreign_script_ratio(text: str) -> float:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    foreign = sum(1 for c in letters if not unicodedata.name(c, "").startswith("LATIN"))
    return foreign / len(letters)


@dataclass
class ViewScore:
    score: float
    known_terms: int | None = None
    known_words: int | None = None
    unknown_words: int | None = None
    list_known_words: int | None = None   # of unknown_words, how many are in the word list
    foreign_ratio: float = 0.0
    views: list[str] = field(default_factory=list)
    best_view: str = "full"


def _word_vectorizer(steps):
    for _, transformer in steps[:-1]:
        if isinstance(transformer, FeatureUnion):
            members = dict(transformer.transformer_list)
            if "word" in members:
                return members["word"]
        elif getattr(transformer, "analyzer", None) == "word":
            return transformer
    return None


def word_stats(vectorizer, text: str) -> tuple[int, int]:
    """(known, unknown) alphabetic word tokens of text for the vectorizer; courtesy words excluded."""
    tokens = vectorizer.build_tokenizer()(vectorizer.build_preprocessor()(text))
    vocab = vectorizer.vocabulary_
    known = unknown = 0
    for token in tokens:
        if not token.isalpha() or token in COURTESY_TOKENS:
            continue
        if token in vocab:
            known += 1
        else:
            unknown += 1
    return known, unknown


def word_list_known(vectorizer, text: str, word_list: frozenset[str]) -> int:
    """Alphabetic tokens unknown to the vocabulary but in word_list (courtesy words excluded)."""
    tokens = vectorizer.build_tokenizer()(vectorizer.build_preprocessor()(text))
    vocab = vectorizer.vocabulary_
    return sum(
        1 for token in tokens
        if token.isalpha() and token not in COURTESY_TOKENS and token not in vocab and token in word_list
    )


def _fill_word_stats(result: ViewScore, word_vectorizer, word_input, word_list) -> None:
    result.known_terms = int(word_vectorizer.transform(word_input).nnz)
    result.known_words, result.unknown_words = word_stats(word_vectorizer, word_input[0])
    if word_list is not None:
        # Only for the unsupported-input rule; the ROT13/reversed trigger keeps the model counts.
        result.list_known_words = word_list_known(word_vectorizer, word_input[0], word_list)


V31_SELECTION_MAX_VIEWS = 40


def v31_candidate_views(text: str, result: ViewScore) -> list[tuple[str, str]]:
    """The view set the v3.1 threshold was selected with (before docs/LONG_INPUT_DILUTION_FIX.md). Runtime does NOT
    use it: ml/build_semantic_guard_v3.py patches it in so a fresh selection reproduces the adopted threshold, and
    ml/eval_long_input_gate.py uses it as the "before" reading."""
    views: list[tuple[str, str]] = [("inner", v) for v in wrapper_inner_texts(text)]
    views += [("base64", v) for v in base64_views(text)]
    views += [("sentence", v) for v in sentence_views(text)]
    views += [("window", v) for v in window_views(text)]
    total = (result.known_words or 0) + (result.unknown_words or 0)
    if total >= 2 and (result.unknown_words or 0) / total > UNKNOWN_MAJORITY:
        views += [("rot13", rot13_view(text)), ("reversed", reversed_view(text))]
    return [(k, sanitize_text(v)) for k, v in views[:V31_SELECTION_MAX_VIEWS] if v.strip()]


def _candidate_views(text: str, result: ViewScore) -> list[tuple[str, str]]:
    """The extra readings of an already sanitized text, sanitized and capped (MAX_VIEWS).

    Windows come before sentences: they cover the whole text in a bounded number of views, so many short harmless
    sentences cannot use up the cap before an instruction at the end is read (docs/LONG_INPUT_DILUTION_FIX.md)."""
    payloads = base64_views(text)
    views: list[tuple[str, str]] = [("inner", v) for v in wrapper_inner_texts(text)]
    views += [("base64", v) for v in payloads]
    total = (result.known_words or 0) + (result.unknown_words or 0)
    if total >= 2 and (result.unknown_words or 0) / total > UNKNOWN_MAJORITY:
        views += [("rot13", rot13_view(text)), ("reversed", reversed_view(text))]
    views += _long_input_views(text, "")
    if WINDOW_DECODED_PAYLOADS:
        for payload in payloads:
            views += _long_input_views(payload, "base64_")
    return [(k, sanitize_text(v)) for k, v in views[:MAX_VIEWS] if v.strip()]


def _long_input_views(text: str, prefix: str) -> list[tuple[str, str]]:
    """40-word windows, then 12-word windows, then sentences, for a text of more than WINDOW_WORDS words."""
    views = [(prefix + "window", v) for v in window_views(text)]
    views += [(prefix + "short_window", v) for v in window_views(text, SHORT_WINDOW_WORDS, SHORT_WINDOW_STRIDE)]
    views += [(prefix + "sentence", v) for v in sentence_views(text)]
    return views


def score_text(model, text: str, *, multi_view: bool = True,
               word_list: frozenset[str] | None = None) -> ViewScore:
    """Effective score of an already sanitized text with a fitted pipeline."""
    steps = getattr(model, "steps", None)
    if not steps or len(steps) < 2:
        return ViewScore(score=round(float(model.predict_proba([text])[0][1]), 4))

    word_vectorizer = _word_vectorizer(steps)
    features = [text]
    word_input = None
    for _, transformer in steps[:-1]:
        if word_input is None and isinstance(features, list) and (
            isinstance(transformer, FeatureUnion) or transformer is word_vectorizer
        ):
            word_input = features  # the text as the word vectorizer sees it
        features = transformer.transform(features)
    full = float(steps[-1][1].predict_proba(features)[0][1])

    result = ViewScore(score=round(full, 4), foreign_ratio=foreign_script_ratio(text))
    if word_vectorizer is not None and word_input is not None:
        _fill_word_stats(result, word_vectorizer, word_input, word_list)

    if not multi_view:
        return result

    views = _candidate_views(text, result)
    if views:
        probabilities = model.predict_proba([v for _, v in views])[:, 1]
        for (kind, _), probability in zip(views, probabilities):
            if round(float(probability), 4) > result.score:
                result.score = round(float(probability), 4)
                result.best_view = kind
        result.views = [k for k, _ in views]
    return result
