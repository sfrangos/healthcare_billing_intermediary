import json
from pathlib import Path


def sample_row() -> dict:
    return {
        "source_schema": "schema_rmg",
        "provider_id": "NPI-1376592048",
        "record_id": "RMG-0001",
        "claim_lifecycle_id": "CLM-LIFE-NPI-1376592048-RMG-0001",
        "claim_tracking_id": None,
        "patient_id": "PT-1001",
        "patient_name": "James Carter",
        "date_of_birth": "1984-03-12",
        "service_date": "2026-01-03",
        "department": "Family Medicine",
        "service_description": "Follow-up visit",
        "cpt_code": "99213",
        "icd10_code": "I10",
        "insurance_provider": "BlueCross BlueShield",
        "charge_amount": 175.0,
        "insurance_due": 130.0,
        "patient_responsibility": 45.0,
        "insurance_paid": 0.0,
        "patient_paid": 0.0,
        "remaining_balance": 175.0,
        "payment_status": "Pending",
    }


RIVERVIEW = {"provider_id": "NPI-1", "name": "Riverview"}


def write_rmg_file(path: Path, *entries: dict, provider: dict = RIVERVIEW) -> None:
    """Write an RMG input file with one valid claim per entry, changed as the entry says."""
    rows = [{**sample_row(), "entry_id": "RMG-0001", **entry} for entry in entries]
    payload = {"provider": provider, "billing_entries": rows}
    path.write_text(json.dumps(payload), encoding="utf-8")


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))
