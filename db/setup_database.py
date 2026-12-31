import sys
from pathlib import Path

from db.postgres_connection import postgres_connection, psycopg

SCHEMA_FILE = Path(__file__).with_name("schema.sql")


def create_tables() -> None:
    """Create all billing tables in one transaction."""
    with postgres_connection() as conn, conn.cursor() as cur:
        cur.execute(SCHEMA_FILE.read_text(encoding="utf-8"))
        conn.commit()


def main() -> int:
    try:
        create_tables()
    except (OSError, ValueError, psycopg.Error):
        print("Setup failed. Check database settings, permissions and existing tables.", file=sys.stderr)
        return 1
    print("Created tables: patients, claims, payment_transactions")
    return 0


if __name__ == "__main__":
    sys.exit(main())
