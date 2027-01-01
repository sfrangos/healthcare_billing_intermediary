import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from db.postgres_connection import postgres_connection, psycopg
from etl.diagnostics import BillingError, BillingParser
from etl.json_files import read_consolidated
from etl.paths import CONSOLIDATED_NAME, OUTPUT_FOLDER, SAMPLE_OUTPUT_FOLDER, check_legacy_folders, check_storage

PATIENT_COLUMNS = ("patient_key", "patient_id", "patient_name", "date_of_birth")
CLAIM_COLUMNS = (
    "internal_billing_id",
    "patient_key",
    "claim_lifecycle_id",
    "claim_tracking_id",
    "record_id",
    "record_version",
    "has_rejected_update",
    "provider_id",
    "provider_name",
    "insurance_provider",
    "service_date",
    "department",
    "service_description",
    "cpt_code",
    "icd10_code",
    "payment_status",
    "charge_amount",
    "adjustment_amount",
    "write_off_amount",
    "insurance_due",
    "patient_responsibility",
    "insurance_paid",
    "patient_paid",
    "insurance_refund",
    "patient_refund",
    "remaining_balance",
    "source_file",
)
# Providers may send these as numbers, but the columns are text.
ID_FIELDS = (
    "patient_id",
    "patient_name",
    "record_id",
    "claim_lifecycle_id",
    "claim_tracking_id",
    "provider_id",
    "provider_name",
    "insurance_provider",
    "department",
    "service_description",
)

INSERT_TRANSACTIONS = """
    INSERT INTO payment_transactions
        (transaction_id, internal_billing_id, record_version, payer, kind, amount, opening_balance, source_file,
         transaction_date, reference, payment_method)
    VALUES
        (%(transaction_id)s, %(internal_billing_id)s, %(record_version)s, %(payer)s, %(kind)s, %(amount)s,
         %(opening_balance)s, %(source_file)s, %(transaction_date)s, %(reference)s, %(payment_method)s)
"""

DELETE_DISPLACED_PATIENTS = """
    DELETE FROM patients
    WHERE patient_key = ANY(%s)
      AND NOT EXISTS (SELECT 1 FROM claims WHERE claims.patient_key = patients.patient_key)
"""


def _upsert(table: str, columns: tuple[str, ...]) -> str:
    """Build an insert that updates the row when the first column, the key, already exists."""
    values = ", ".join(f"%({column})s" for column in columns)
    updates = ", ".join(f"{column} = EXCLUDED.{column}" for column in columns[1:])
    return (
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({values}) "
        f"ON CONFLICT ({columns[0]}) DO UPDATE SET {updates}"
    )


def _patient_key(row: dict[str, Any]) -> str:
    """Identify a patient the way the patient view does: by ID, name and date of birth."""
    identity = json.dumps([row["patient_id"], row.get("patient_name"), row["date_of_birth"]])
    return f"pt_{hashlib.sha256(identity.encode('utf-8')).hexdigest()[:20]}"


def _as_text(value: Any) -> str | None:
    if value is not None and type(value) not in (str, int, float):
        raise BillingError("Identifiers and names must be text or numbers.")
    return None if value is None else str(value)


def _database_row(row: dict[str, Any]) -> dict[str, Any]:
    if not row.get("internal_billing_id") or "patient_id" not in row or "date_of_birth" not in row:
        raise ValueError("Missing claim or patient identity in consolidated file")
    ids = {field: _as_text(row.get(field)) for field in ID_FIELDS}
    return {**dict.fromkeys(CLAIM_COLUMNS), **row, **ids, "patient_key": _patient_key(row)}


def load_claims(consolidated_path: Path = OUTPUT_FOLDER / CONSOLIDATED_NAME) -> int:
    """Add or update every consolidated claim in one transaction and return how many there were."""
    if consolidated_path.parent == OUTPUT_FOLDER:
        check_legacy_folders()
    if consolidated_path.resolve() != SAMPLE_OUTPUT_FOLDER / CONSOLIDATED_NAME:
        check_storage(consolidated_path.parent)
    claims = read_consolidated(consolidated_path)["consolidated_billing_entries"]
    rows = [_database_row(row) for row in claims]
    if not rows:
        return 0
    claim_ids = [row["internal_billing_id"] for row in rows]
    transactions = [
        {**entry, "internal_billing_id": row["internal_billing_id"]}
        for row in rows for entry in row["payment_history"]
    ]
    patients = {row["patient_key"]: row for row in rows}
    with postgres_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT patient_key FROM claims WHERE internal_billing_id = ANY(%s) FOR UPDATE", (claim_ids,))
        previous_patients = {key for (key,) in cur.fetchall()}
        cur.executemany(_upsert("patients", PATIENT_COLUMNS), list(patients.values()))
        cur.executemany(_upsert("claims", CLAIM_COLUMNS), rows)
        cur.execute("DELETE FROM payment_transactions WHERE internal_billing_id = ANY(%s)", (claim_ids,))
        if transactions:
            cur.executemany(INSERT_TRANSACTIONS, transactions)
        displaced = previous_patients.difference(patients)
        if displaced:
            cur.execute(DELETE_DISPLACED_PATIENTS, (list(displaced),))
        conn.commit()
    return len(rows)


def main(arguments: list[str] | None = None) -> int:
    parser = BillingParser("Load the consolidated claims into PostgreSQL.")
    parser.add_argument("file", type=Path, nargs="?", default=OUTPUT_FOLDER / CONSOLIDATED_NAME)
    try:
        print(f"Loaded claims: {load_claims(parser.parse_args(arguments).file)}")
    except psycopg.Error as exc:
        column = exc.diag.column_name
        field = f" in {column}" if column in PATIENT_COLUMNS + CLAIM_COLUMNS else ""
        print(f"Error, nothing was loaded: {type(exc).__name__}{field}", file=sys.stderr)
        return 1
    except BillingError as exc:
        print(f"Error, nothing was loaded. {exc}", file=sys.stderr)
        return 1
    except FileNotFoundError:
        print("Error, nothing was loaded: consolidated file not found.", file=sys.stderr)
        return 1
    except (OSError, ValueError):
        print("Error, nothing was loaded. Check the consolidated file and connection settings.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
