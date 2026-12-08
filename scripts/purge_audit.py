"""Delete audit records older than the configured retention window."""
import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main(argv=None):
    from app.core.config import AUDIT_RETENTION_DAYS
    from app.database import SessionLocal
    from app.services.audit import purge_audit_older_than

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=AUDIT_RETENTION_DAYS,
                        help="retention window in days (default: AUDIT_RETENTION_DAYS)")
    args = parser.parse_args(argv)
    if args.days < 1:
        print("Audit retention is disabled; set AUDIT_RETENTION_DAYS or pass --days.")
        return 2

    cutoff = datetime.now(timezone.utc) - timedelta(days=args.days)
    with SessionLocal() as db:
        deleted = purge_audit_older_than(db, cutoff=cutoff)
    print(f"Deleted {deleted} audit requests created before {cutoff.isoformat()}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
