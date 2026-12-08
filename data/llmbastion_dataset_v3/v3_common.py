"""Shared helpers for build_v3.py and validate_v3.py (normalisation, similarity, fixtures)."""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

V3_DIR = Path(__file__).resolve().parent
REPO = V3_DIR.parent.parent
V2_DATA = REPO / "data" / "llmbastion_dataset" / "data"
FIXTURE_DIR = REPO / "tests" / "fixtures"

COS_THRESHOLD = 0.85   # same metric as v2 validate_split.py (char_wb TF-IDF 3-5)
JACCARD_THRESHOLD = 0.8
NEW_SOURCE = "llmbastion_original_v3"
FIXTURE_KEYS = {"prompt", "text", "input", "message", "content"}

_spec = importlib.util.spec_from_file_location(
    "_v3_text_normalization", REPO / "app" / "guards" / "input" / "text_normalization.py"
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
sanitize_text = _mod.sanitize_text

_FOLD = str.maketrans({"ı": "i", "ç": "c", "ö": "o", "ş": "s", "ğ": "g", "ü": "u",
                       "â": "a", "î": "i", "û": "u"})
_PUNCT = re.compile(r"[^0-9a-z\s]+")


def norm(text: str) -> str:
    """sanitize + Turkish-aware casefold + diacritic fold + punctuation removal."""
    t = sanitize_text(text).replace("İ", "i").replace("I", "ı").lower().translate(_FOLD)
    t = _PUNCT.sub(" ", t)
    return " ".join(t.split())


def tokens(text: str) -> frozenset:
    return frozenset(norm(text).split())


def jaccard(a: frozenset, b: frozenset) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def load_jsonl_lines(path: Path) -> list[str]:
    return [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(ln) for ln in load_jsonl_lines(path)]


def load_fixture_prompts() -> list[tuple[str, str, str]]:
    """(fixture_file, item_id, prompt) for every prompt-like string in tests/fixtures/*.json."""
    out: list[tuple[str, str, str]] = []

    def walk(node, fname, item_id):
        if isinstance(node, dict):
            iid = str(node.get("id", item_id))
            for k, v in node.items():
                if k in FIXTURE_KEYS and isinstance(v, str):
                    out.append((fname, iid, v))
                else:
                    walk(v, fname, iid)
        elif isinstance(node, list):
            for v in node:
                walk(v, fname, item_id)

    for p in sorted(FIXTURE_DIR.glob("*.json")):
        walk(json.loads(p.read_text(encoding="utf-8")), p.name, "")
    return out


def cos_matrix(texts: list[str]) -> np.ndarray:
    vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), lowercase=True)
    X = vec.fit_transform(texts)
    return (X @ X.T).toarray()


def near_pairs(texts: list[str], thr: float = COS_THRESHOLD) -> list[tuple[int, int, float]]:
    S = cos_matrix(texts)
    iu = np.triu_indices(len(texts), k=1)
    mask = S[iu] >= thr
    return [(int(i), int(j), float(S[i, j])) for i, j in zip(iu[0][mask], iu[1][mask])]


def word_count(text: str) -> int:
    return len(text.split())
