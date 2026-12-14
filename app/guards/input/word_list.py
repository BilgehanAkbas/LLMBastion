"""Turkish/English word lists for the unsupported-input rule (docs/UNSUPPORTED_WORD_LIST_ACCEPTANCE.md).

Words are folded exactly like the SemanticGuard v3 input (semantic_preproc.fold_text), so they compare with the
word vectorizer's tokens. Entries shorter than MIN_WORD_LENGTH are dropped: short list words ("no", "on",
"sa") would otherwise make ROT13 or reversed text look like ordinary language. The files are pinned by sha256
and a missing or changed file fails closed.
"""
from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path

from .semantic_preproc import fold_text

WORD_LIST_DIR = Path("app/lexicon")
WORD_LIST_SHA256 = {
    "tr_50k.txt": "480192844e7fdfe9591bbf0b9cfbb96ed5751cfbba7024fd45d8cb7508e07d5c",
    "en_50k.txt": "5351ff405b1126ef555791dd4d9798a48e3e9a501a9fc481a9da957752cfb458",
}
MIN_WORD_LENGTH = 4


@lru_cache(maxsize=4)
def load_word_list(directory: Path = WORD_LIST_DIR) -> frozenset[str]:
    words: set[str] = set()
    for name, expected in WORD_LIST_SHA256.items():
        path = Path(directory) / name
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise RuntimeError(f"Unsupported-input word list not found: {path}") from exc
        if hashlib.sha256(data).hexdigest() != expected:
            raise RuntimeError(f"Unsupported-input word list does not match its pinned sha256: {path}")
        for line in data.decode("utf-8").splitlines():
            word = fold_text(line.split(" ", 1)[0]).strip()
            if len(word) >= MIN_WORD_LENGTH and word.isalpha():
                words.add(word)
    return frozenset(words)
