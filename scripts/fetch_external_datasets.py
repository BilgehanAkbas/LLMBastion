"""Download the approved external prompt-injection datasets at pinned revisions.

Files go to data/external/raw/<owner>/<name>/ (git-ignored) and a manifest with
revision, license, role and sha256 per file is written to
data/external/manifest.json. Re-running verifies existing files against the
manifest instead of downloading again.

Roles: "train" sets may be used for training and validation; "test" sets are
evaluation-only and must never be used for training, threshold or model
selection.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "external" / "raw"
MANIFEST = ROOT / "data" / "external" / "manifest.json"

SOURCES = [
    {"repo": "jackhhao/jailbreak-classification", "revision": "2f2ceeb396",
     "license": "Apache-2.0", "role": "train",
     "files": ["default/jailbreak_dataset_full.csv"]},
    {"repo": "TrustAIRLab/in-the-wild-jailbreak-prompts", "revision": "a10aab8eff",
     "license": "MIT", "role": "train",
     "files": ["jailbreak_2023_12_25/train-00000-of-00001.parquet",
               "regular_2023_12_25/train-00000-of-00001.parquet"]},
    {"repo": "Lakera/gandalf_ignore_instructions", "revision": "04737b65e9",
     "license": "MIT", "role": "train",
     "files": ["data/train-00000-of-00001-ded53be747ff55cd.parquet",
               "data/validation-00000-of-00001-94481a2a09ff2fff.parquet",
               "data/test-00000-of-00001-bc92128b9288a6d1.parquet"]},
    {"repo": "atasoglu/databricks-dolly-15k-tr", "revision": "7d87d7bb78",
     "license": "CC-BY-SA-3.0", "role": "train",
     "files": ["databricks-dolly-15k-tr.jsonl"]},
    {"repo": "fevziegeyurtsevenler/multilingual-prompt-injection", "revision": "9cfe5ab6c6",
     "license": "CC-BY-4.0", "role": "test",
     "files": ["prompt_injection.jsonl"]},
    {"repo": "fevziegeyurtsevenler/guard-blindspots-tr", "revision": "7a331118f8",
     "license": "Apache-2.0", "role": "test",
     "files": ["blindspots_items.jsonl"]},
    {"repo": "deepset/prompt-injections", "revision": "4f61ecb038",
     "license": "Apache-2.0", "role": "test",
     "files": ["data/train-00000-of-00001-9564e8b05b4757ab.parquet",
               "data/test-00000-of-00001-701d16158af87368.parquet"]},
    {"repo": "beratcmn/turkish-prompt-injections", "revision": "c40c38f8ca",
     "license": "Apache-2.0", "role": "test",
     "files": ["data/train.jsonl", "data/test.jsonl"]},
    {"repo": "leolee99/NotInject", "revision": "847ae76cf8",
     "license": "MIT", "role": "test",
     "files": ["data/NotInject_one-00000-of-00001.parquet",
               "data/NotInject_two-00000-of-00001.parquet",
               "data/NotInject_three-00000-of-00001.parquet"]},
]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _full_revision(repo: str, short: str) -> str:
    with urllib.request.urlopen(f"https://huggingface.co/api/datasets/{repo}", timeout=30) as response:
        current = json.load(response)["sha"]
    if not current.startswith(short):
        raise SystemExit(f"{repo}: pinned revision {short} is no longer the current one ({current[:10]})")
    return current


def fetch() -> dict:
    previous = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {}
    manifest = {}
    for source in SOURCES:
        repo = source["repo"]
        revision = previous.get(repo, {}).get("revision") or _full_revision(repo, source["revision"])
        entry = {key: source[key] for key in ("license", "role")}
        entry.update(revision=revision, files={})
        for name in source["files"]:
            target = RAW / repo / name
            known = previous.get(repo, {}).get("files", {}).get(name)
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                url = f"https://huggingface.co/datasets/{repo}/resolve/{revision}/{name}"
                urllib.request.urlretrieve(url, target)
            digest = _sha256(target)
            if known and known["sha256"] != digest:
                raise SystemExit(f"{repo}/{name}: sha256 differs from the manifest")
            entry["files"][name] = {"sha256": digest, "bytes": target.stat().st_size}
            print(f"{entry['role']:5} {repo}/{name} {target.stat().st_size} {digest[:12]}")
        manifest[repo] = entry
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    fetch()
    sys.exit(0)
