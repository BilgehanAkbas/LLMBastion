from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from pathlib import Path

import joblib
import sklearn

from ...core.config import SEMANTIC_GUARD_VERSION, SEMANTIC_THRESHOLDS, UNSUPPORTED_WORD_LIST
from .semantic_views import score_text
from .text_normalization import sanitize_text
from .word_list import load_word_list


MODEL_PATHS = {
    "v2": Path("app/artifacts/semantic_guard_v2.joblib"),
    "v3": Path("app/artifacts/semantic_guard_v3.joblib"),
}
BUILD_COMMANDS = {
    "v2": "python ml/build_semantic_guard_v2_artifact.py",
    "v3": "python ml/build_semantic_guard_v3.py",
}
# Versions with multi-view scoring, the unsupported-input rule and the extended courtesy list (v3.1).
V3_FAMILY = frozenset({"v3"})
DEFAULT_MODEL_PATH = MODEL_PATHS[SEMANTIC_GUARD_VERSION]   # artifact of the configured version
ARTIFACT_FORMAT_VERSION = 1


@dataclass(frozen=True)
class SemanticGuardResult:
    score: float
    # Number of non-zero WORD vocabulary features (unigrams/bigrams the word
    # vectorizer knows); None when the artifact is not a feature pipeline.
    # Zero means no known word: char n-grams do not count, the score is then
    # driven by sub-word fragments only and is not evidence of safety.
    known_terms: int | None = None
    # Alphabetic WORD tokens (courtesy words excluded) known / unknown to the
    # word vocabulary, share of non-Latin letters, and which view gave the score.
    known_words: int | None = None
    unknown_words: int | None = None
    # Of unknown_words, how many are in the Turkish/English word list; None when the list is off.
    list_known_words: int | None = None
    foreign_ratio: float = 0.0
    best_view: str = "full"


class SemanticGuard:
    """ML detector that returns an attack probability only."""

    def __init__(
        self,
        model_path: str | Path | None = None,
        *,
        version: str | None = None,
        multi_view: bool | None = None,
        word_list: bool | None = None,
    ):
        # version "v2": whole-text scoring of the frozen v2 artifact, v2 meta check, no v3.1 views and no
        # unsupported-input rule (see semantic_decision). version "v3": multi-view scoring, sha256 and
        # threshold checks. Default: SEMANTIC_GUARD_VERSION from the configuration (v2).
        self.version = (version or SEMANTIC_GUARD_VERSION).lower()
        if self.version not in MODEL_PATHS:
            raise ValueError("SemanticGuard version must be v2 or v3")
        self.multi_view = (self.version in V3_FAMILY) if multi_view is None else multi_view
        self.model_path = Path(model_path) if model_path is not None else MODEL_PATHS[self.version]
        self._model = None
        # analyze() runs in a thread pool; the lock makes the lazy first load happen once.
        self._load_lock = threading.Lock()
        # Word list for the unsupported-input rule (v3 family only); default UNSUPPORTED_WORD_LIST.
        use_list = UNSUPPORTED_WORD_LIST if word_list is None else word_list
        self.word_list_enabled = bool(use_list) and self.version in V3_FAMILY
        self._word_list = None

    @property
    def build_command(self) -> str:
        return BUILD_COMMANDS[self.version]

    @property
    def _rebuild_hint(self) -> str:
        return "Activate the project virtual environment and rebuild with: " + self.build_command

    @property
    def metadata_path(self) -> Path:
        return self.model_path.with_suffix(".meta.json")

    def _load_metadata(self) -> dict:
        if not self.metadata_path.exists():
            raise RuntimeError(
                "SemanticGuard artifact metadata not found. " + self._rebuild_hint
            )

        try:
            metadata = json.loads(
                self.metadata_path.read_text(
                    encoding="utf-8"
                )
            )
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(
                "SemanticGuard artifact metadata is invalid. " + self._rebuild_hint
            ) from exc

        if not isinstance(metadata, dict):
            raise RuntimeError(
                "SemanticGuard artifact metadata must be a JSON object."
            )

        return metadata

    def _validate_runtime_compatibility(self) -> None:
        metadata = self._load_metadata()

        artifact_format = metadata.get("artifact_format")
        if artifact_format != ARTIFACT_FORMAT_VERSION:
            raise RuntimeError(
                "Unsupported SemanticGuard artifact format: "
                f"{artifact_format!r}. " + self._rebuild_hint
            )

        guard_version = metadata.get(
            "semantic_guard_version"
        )
        if guard_version != self.version:
            raise RuntimeError(
                "SemanticGuard artifact version mismatch: "
                f"artifact={guard_version!r}, "
                f"runtime={self.version!r}. " + self._rebuild_hint
            )

        artifact_sklearn = metadata.get(
            "scikit_learn_version"
        )
        runtime_sklearn = sklearn.__version__

        if not isinstance(artifact_sklearn, str):
            raise RuntimeError(
                "SemanticGuard artifact metadata does not contain "
                "a valid scikit_learn_version. " + self._rebuild_hint
            )

        if artifact_sklearn != runtime_sklearn:
            raise RuntimeError(
                "SemanticGuard scikit-learn version mismatch: "
                f"artifact={artifact_sklearn}, "
                f"runtime={runtime_sklearn}. " + self._rebuild_hint
            )

        if self.version == "v2":
            return  # the frozen v2 meta carries no threshold or hash; version/format/sklearn checked above

        # One source of truth for the decision threshold: app.core.config.
        threshold = metadata.get("selected_threshold")
        if (
            isinstance(threshold, bool)
            or not isinstance(threshold, (int, float))
            or abs(threshold - SEMANTIC_THRESHOLDS[self.version]) > 1e-9
        ):
            raise RuntimeError(
                "SemanticGuard artifact threshold does not match "
                f"SEMANTIC_THRESHOLDS['{self.version}']={SEMANTIC_THRESHOLDS[self.version]}: "
                f"artifact={threshold!r}. " + self._rebuild_hint
            )

        # Integrity check before unpickling anything.
        expected_sha = metadata.get("joblib_sha256")
        if not isinstance(expected_sha, str) or len(expected_sha) != 64:
            raise RuntimeError(
                "SemanticGuard artifact metadata does not contain "
                "a valid joblib_sha256. " + self._rebuild_hint
            )
        digest = hashlib.sha256()
        with self.model_path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected_sha.lower():
            raise RuntimeError(
                "SemanticGuard model artifact does not match its recorded "
                "sha256 (corrupt or replaced). " + self._rebuild_hint
            )

    def _load_model(self):
        if self._model is not None:
            return self._model
        with self._load_lock:
            if self._model is None:
                self._model = self._load_model_unlocked()
        return self._model

    def _load_model_unlocked(self):
        if not self.model_path.exists():
            raise RuntimeError(
                "SemanticGuard model artifact not found. Run: " + self.build_command
            )

        # Validate metadata and hash before unpickling the sklearn artifact.
        self._validate_runtime_compatibility()

        try:
            loaded_model = joblib.load(self.model_path)
        except Exception as exc:
            raise RuntimeError(
                "SemanticGuard model artifact could not be loaded. "
                + self._rebuild_hint
            ) from exc

        if not callable(getattr(loaded_model, "predict_proba", None)):
            raise RuntimeError(
                "SemanticGuard model must implement predict_proba()."
            )

        return loaded_model

    def _load_word_list(self):
        if self.word_list_enabled and self._word_list is None:
            with self._load_lock:
                if self._word_list is None:
                    self._word_list = load_word_list()   # fails closed on a missing or changed file
        return self._word_list

    def ensure_ready(self) -> None:
        """Load and validate the runtime artifact (and word list, when on) without scoring input."""
        self._load_model()
        self._load_word_list()

    def analyze(self, text: str) -> SemanticGuardResult:
        if not isinstance(text, str):
            raise TypeError(
                "SemanticGuard input must be a string"
            )

        model = self._load_model()
        # Invisible characters and look-alike letters would otherwise hide an
        # attack from the model. The v3 pipeline folds case/dotless-i/accents
        # itself (semantic_preproc), so training and inference match.
        view = score_text(model, sanitize_text(text), multi_view=self.multi_view,
                          word_list=self._load_word_list())
        return SemanticGuardResult(
            score=view.score,
            known_terms=view.known_terms,
            known_words=view.known_words,
            unknown_words=view.unknown_words,
            list_known_words=view.list_known_words,
            foreign_ratio=view.foreign_ratio,
            best_view=view.best_view,
        )
