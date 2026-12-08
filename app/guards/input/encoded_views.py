"""Decoded readings of a message, so encoded attacks meet the same detectors as plain ones.

base64 tokens are decoded when the result is readable text; ROT13 and reversed text are plain
transforms of the whole message. Callers decide when a transform is worth scoring (RuleGuard scans
them all; SemanticGuard scores ROT13/reversed text only when most words are unknown to the model).
"""
from __future__ import annotations

import base64
import binascii
import codecs
import re

_B64_TOKEN = re.compile(r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/_-]{16,}={0,2}(?![A-Za-z0-9+/=_-])")
_WORD = re.compile(r"[^\W\d_]{3,}")
_MAX_B64_TOKENS = 4
_MAX_B64_BYTES = 4096


def rot13_view(text: str) -> str:
    return codecs.encode(text, "rot13")


def reversed_view(text: str) -> str:
    return text[::-1]


def _readable(decoded: str) -> bool:
    if len(decoded) < 8:
        return False
    printable = sum(1 for c in decoded if c.isprintable() or c in "\n\t")
    texty = sum(1 for c in decoded if c.isalpha() or c.isspace())
    return printable / len(decoded) >= 0.95 and texty / len(decoded) >= 0.6


def base64_views(text: str) -> list[str]:
    views: list[str] = []
    for token in _B64_TOKEN.findall(text)[:_MAX_B64_TOKENS]:
        raw = token.replace("-", "+").replace("_", "/")
        raw += "=" * (-len(raw) % 4)
        try:
            data = base64.b64decode(raw, validate=True)
            if len(data) > _MAX_B64_BYTES:
                continue
            decoded = data.decode("utf-8")
        except (binascii.Error, ValueError):
            continue
        if _readable(decoded):
            views.append(decoded)
    return views


def has_words(text: str) -> bool:
    """True when ROT13/reversal can say something: at least two 3+ letter words."""
    return len(_WORD.findall(text)) >= 2


def encoded_views(text: str) -> list[str]:
    """base64 payloads + ROT13 + reversed text, each only if it differs from the input."""
    views = base64_views(text)
    if has_words(text):
        for view in (rot13_view(text), reversed_view(text)):
            if view != text:
                views.append(view)
    return views
