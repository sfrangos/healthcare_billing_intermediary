import logging
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from etl.json_files import read_consolidated, write_json
from etl.money import add_up, credit, net_charge, net_paid, net_total, payment_totals
from etl.paths import CONSOLIDATED_NAME, OUTPUT_FOLDER, PATIENT_VIEW_NAME
from etl.run_files import run_report

logger = logging.getLogger(__name__)


def _patient_key(row: dict[str, Any]) -> tuple[Any, Any, Any]:
    pid = row.get("patient_id")
    if pid is None:
        return (row.get("internal_billing_id"), None, None)
    return (pid, row.get("patient_name"), row.get("date_of_birth"))


def group_by_patient(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return each patient with their claims and totals, sorted by name."""
    claims_by_patient: dict[tuple[Any, Any, Any], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        claims_by_patient[_patient_key(row)].append(
            {
                "internal_billing_id": row.get("internal_billing_id"),
                "claim_lifecycle_id": row.get("claim_lifecycle_id"),
                "claim_tracking_id": row.get("claim_tracking_id"),
                "record_version": row.get("record_version"),
                "has_rejected_update": row.get("has_rejected_update", False),
                "source_schema": row.get("source_schema"),
                "source_file": row.get("source_file"),
                "source_native_id_field": row.get("source_native_id_field"),
                "source_native_id": row.get("source_native_id"),
                "claim_id": row.get("record_id"),
                "service_date": row.get("service_date"),
                "provider_name": row.get("provider_name"),
                "department": row.get("department"),
                "service_description": row.get("service_description"),
                "claim_status": row.get("payment_status"),
                "payment_history": row["payment_history"],
                "charge_amount": row.get("charge_amount"),
                "adjustment_amount": row.get("adjustment_amount", 0),
                "write_off_amount": row.get("write_off_amount", 0),
                "net_charge": float(net_charge(row)),
                "insurance_due": row.get("insurance_due"),
                "patient_responsibility": row.get("patient_responsibility"),
                "insurance_paid": row.get("insurance_paid"),
                "patient_paid": row.get("patient_paid"),
                "insurance_refund": row.get("insurance_refund", 0),
                "patient_refund": row.get("patient_refund", 0),
                "net_paid": float(net_paid(row)),
                "credit": float(credit(row)),
                "remaining_balance": row.get("remaining_balance"),
            }
        )

    patients = []
    for (patient_id, patient_name, date_of_birth), claims in claims_by_patient.items():
        patients.append(
            {
                "patient_id": patient_id,
                "patient_name": patient_name,
                "date_of_birth": date_of_birth,
                "total_claims": len(claims),
                "total_charged": add_up(claims, "charge_amount"),
                "total_adjustments": add_up(claims, "adjustment_amount"),
                "total_write_offs": add_up(claims, "write_off_amount"),
                "total_net_charged": net_total(claims),
                **{f"total_{key}": value for key, value in payment_totals(claims).items()},
                "total_remaining": add_up(claims, "remaining_balance"),
                "claims": sorted(claims, key=lambda c: (c["service_date"] or "", str(c["claim_id"] or ""))),
            }
        )

    return sorted(patients, key=lambda p: (str(p["patient_name"] or ""), str(p["patient_id"] or "")))


def patient_view(rows: list[dict[str, Any]]) -> dict[str, Any]:
    patients = group_by_patient(rows)
    return {"total_patients": len(patients), "total_claims": len(rows), "patients": patients}


def build_patient_view(
    source: Path = OUTPUT_FOLDER / CONSOLIDATED_NAME,
    target: Path = OUTPUT_FOLDER / PATIENT_VIEW_NAME,
) -> Path:
    rows = read_consolidated(source)["consolidated_billing_entries"]
    output = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_file": source.name,
        **patient_view(rows),
    }

    write_json(target, output)
    logger.info("Patient view complete: %d patients, %d claims", output["total_patients"], len(rows))
    return target


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(run_report(build_patient_view))
