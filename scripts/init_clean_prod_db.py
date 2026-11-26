"""Initialize a clean production SQLite database for WHC deployment.

Creates a brand-new database file with the full Quotelytics schema (core + normalized
rate sheets + failsafe tables) and bootstraps the initial ADMIN account from
QUOTELYTICS_ADMIN_EMAIL and QUOTELYTICS_ADMIN_PASSWORD, with zero test/dev records.

Usage:
    QUOTELYTICS_ADMIN_EMAIL=admin@yourdomain.com \
    QUOTELYTICS_ADMIN_PASSWORD="StrongPassword123!" \
    python scripts/init_clean_prod_db.py --output /opt/quotelytics/quotelytics.db
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize a clean production Quotelytics SQLite database.")
    parser.add_argument(
        "--output",
        required=True,
        help="Path for the new production SQLite database file.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite the target file if it already exists.",
    )
    args = parser.parse_args()

    target = Path(args.output).resolve()
    if target.exists():
        if not args.overwrite:
            print(f"ERROR: Target database already exists: {target}. Pass --overwrite to replace it.", file=sys.stderr)
            return 1
        target.unlink()

    target.parent.mkdir(parents=True, exist_ok=True)
    os.environ["QUOTELYTICS_DB_PATH"] = str(target)
    os.environ["FAILSAFE_DB_PATH"] = str(target)

    from services.db_service import init_db, get_connection
    from services.quotelytics_db_service import init_quotelytics_db

    init_db()
    init_quotelytics_db()

    conn = get_connection()
    try:
        user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        admin_count = conn.execute("SELECT COUNT(*) FROM users WHERE role = 'ADMIN'").fetchone()[0]
    finally:
        conn.close()

    print(f"Initialized clean production database at: {target}")
    print(f"Users: {user_count} (Admins: {admin_count})")
    if admin_count == 0:
        print(
            "WARNING: No ADMIN account was bootstrapped. Set QUOTELYTICS_ADMIN_EMAIL and "
            "QUOTELYTICS_ADMIN_PASSWORD (>= 12 chars) before running.",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
