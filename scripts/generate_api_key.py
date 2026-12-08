"""Generate a client API key and the SHA-256 digest for API_KEY_HASHES."""
from pathlib import Path
import secrets
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from app.services.api_auth import hash_api_key

    key = f"lbk_{secrets.token_urlsafe(32)}"
    print(f"API key (give to the client, shown once): {key}")
    print(f"Add to API_KEY_HASHES:                    {hash_api_key(key)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
