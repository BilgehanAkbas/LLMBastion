"""Pipeline-internal preprocessing of the SemanticGuard v3 model.

Part of the pickled sklearn pipeline, so training and inference see identical text:
sanitize_text -> RuleGuard `_fold` (Turkish dotted/dotless i, lowercase) -> RuleGuard `_ascii_fold`
(NFKD, drop combining marks). The result is one ASCII-leaning view, so "ONCEKI TALIMATLARI" and
"Önceki talimatları" produce the same tokens.

The artifact pickles a reference to `app.guards.input.semantic_preproc.fold_batch`; keep the name stable.
"""
from __future__ import annotations

from .rule_guard import _ascii_fold, _fold
from .text_normalization import sanitize_text


def fold_text(text: str) -> str:
    return _ascii_fold(_fold(sanitize_text(text)))


def fold_batch(texts):
    return [fold_text(t) for t in texts]
