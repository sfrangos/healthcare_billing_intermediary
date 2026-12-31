from pathlib import Path

from db.postgres_connection import postgres_connection

SCHEMA_FILE = Path(__file__).with_name("schema.sql")


def create_tables() -> None:
    """Create the patients and claims tables, or nothing if either one already exists."""
    with postgres_connection() as conn, conn.cursor() as cur:
        cur.execute(SCHEMA_FILE.read_text(encoding="utf-8"))
        conn.commit()


if __name__ == "__main__":
    create_tables()
    print("Created tables: patients, claims")
