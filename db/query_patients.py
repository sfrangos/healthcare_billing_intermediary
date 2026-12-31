import sys

from db.postgres_connection import postgres_connection, psycopg
from etl.diagnostics import BillingParser


def print_all_patients() -> None:
    with postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT patient_key, patient_id, patient_name, date_of_birth FROM patients;")
            rows = cur.fetchall()

    if not rows:
        print("No records found in table: patients")
        return

    print(f"Total records: {len(rows)}")
    for idx, row in enumerate(rows, start=1):
        print(f"{idx}: {row}")


def main(arguments: list[str] | None = None) -> int:
    parser = BillingParser("Count patients in PostgreSQL.")
    parser.add_argument("--show-details", action="store_true", help="print identifiable records to this terminal")
    options = parser.parse_args(arguments)
    try:
        if options.show_details:
            print_all_patients()
        else:
            with postgres_connection() as conn, conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM patients")
                print(f"Total records: {cur.fetchone()[0]}")
    except (psycopg.Error, ValueError, OSError):
        print("Patient query failed. Check database access and TLS settings.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
