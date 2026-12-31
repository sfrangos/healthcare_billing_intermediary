import json
from pathlib import Path

import pytest

from etl.billing_validators import DEFAULT_RECORD_VALIDATOR
from etl.build_billing_summary import build_billing_summary
from etl.build_patient_claims_view import build_patient_view
from etl.diagnostics import BillingError
from etl.json_files import read_consolidated
from etl.money import payer_net_total
from etl.paths import CONSOLIDATED_NAME, ERROR_NAME, PATIENT_VIEW_NAME, SUMMARY_NAME
from etl.pipeline import run_pipeline
from etl.recovery import check_recovery
from tests.helpers import read, sample_row, write_rmg_file

EXCESS = {"insurance_paid": 140, "patient_paid": 50, "payment_status": "Overpaid", "remaining_balance": -15}
PARTIAL = {**EXCESS, "insurance_refund": 9.99, "patient_refund": 5, "remaining_balance": -0.01}
SETTLED = {**PARTIAL, "insurance_refund": 10, "remaining_balance": 0, "payment_status": "Paid"}


@pytest.mark.parametrize("change", [
    EXCESS, PARTIAL, SETTLED,
    {"insurance_paid": 150, "patient_paid": 30, "insurance_refund": 5,
     "payment_status": "Paid", "remaining_balance": 0},
    {"insurance_paid": 100, "patient_paid": 80, "patient_refund": 5,
     "payment_status": "Complete", "remaining_balance": 0},
    {"insurance_paid": 140, "payment_status": "Partially Paid", "remaining_balance": 35},
    {"write_off_amount": 175, "insurance_due": 0, "patient_responsibility": 0,
     "insurance_paid": 100, "insurance_refund": 100, "payment_status": "Written Off", "remaining_balance": 0},
    {"adjustment_amount": -5, "write_off_amount": 10, "insurance_due": 115, "insurance_paid": 120,
     "patient_paid": 45, "insurance_refund": 4, "remaining_balance": -1, "payment_status": "Overpaid"},
])
def test_status_uses_net_payments(change: dict) -> None:
    assert DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), **change}) == []


@pytest.mark.parametrize("field", ["insurance_refund", "patient_refund"])
@pytest.mark.parametrize("invalid", [None, False, "1", [], {}, float("nan"), float("inf"), -0.01, 0.001, 10**10])
def test_refunds_require_nonnegative_money(field: str, invalid: object) -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), field: invalid})
    assert any(field in message for message in errors)


@pytest.mark.parametrize(("change", "reason"), [
    ({**EXCESS, "insurance_refund": 10.01, "remaining_balance": -4.99}, "insurance_refund exceeds"),
    ({**EXCESS, "patient_refund": 5.01, "remaining_balance": -9.99}, "patient_refund exceeds"),
    ({"insurance_paid": 150, "patient_paid": 30, "insurance_refund": 5.01,
      "remaining_balance": 0.01}, "claim credit"),
    ({"insurance_paid": 100, "patient_paid": 75, "patient_refund": 0.01,
      "remaining_balance": 0}, "claim credit"),
    ({**SETTLED, "charge_amount": 175.01, "payment_status": "Pending",
      "remaining_balance": 0.01}, "claim credit"),
    ({**SETTLED, "payment_status": "Overpaid"}, "Overpaid"),
    ({**PARTIAL, "payment_status": "Paid"}, "Paid"),
    ({**PARTIAL, "remaining_balance": -0.02}, "remaining_balance"),
    ({**SETTLED, "payment_status": "Complete", "remaining_balance": -0.01}, "remaining_balance"),
])
def test_refund_limits_and_balance_are_exact(change: dict, reason: str) -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), **change})
    assert any(reason in message for message in errors), errors


def test_refunds_replace_previous_amounts_and_preserve_rejected_evidence(tmp_path: Path) -> None:
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()

    def deliver(change: dict) -> dict:
        write_rmg_file(inputs / "a.json", change)
        run_pipeline(inputs, outputs)
        return read(outputs / CONSOLIDATED_NAME)["consolidated_billing_entries"][0]

    assert deliver(EXCESS)["record_version"] == 1
    assert deliver({**EXCESS, "patient_refund": 0})["record_version"] == 1
    assert deliver(PARTIAL)["record_version"] == 2
    assert deliver(PARTIAL)["record_version"] == 2
    before = read(outputs / SUMMARY_NAME)["totals"]
    for _ in range(2):
        flagged = deliver({**SETTLED, "patient_refund": 5.01})
        assert flagged["has_rejected_update"] and flagged["record_version"] == 2
        assert flagged["insurance_refund"] == 9.99
        assert read(outputs / SUMMARY_NAME)["totals"] == before
    rejected, = read(outputs / ERROR_NAME)["erroneous_records"]
    assert rejected["record"]["patient_refund"] == 5.01
    assert check_recovery(inputs, outputs) == 0
    corrected = deliver(SETTLED)
    assert corrected["record_version"] == 3 and not corrected["has_rejected_update"]
    assert read(outputs / ERROR_NAME)["erroneous_records"] == []
    assert read(outputs / SUMMARY_NAME)["totals"]["credits"] == 0
    assert deliver(EXCESS)["record_version"] == 4
    assert read(outputs / SUMMARY_NAME)["totals"]["refunded"] == 0


def test_credits_are_not_offset_by_other_debts(tmp_path: Path) -> None:
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()
    write_rmg_file(inputs / "a.json", PARTIAL, {"claim_lifecycle_id": "debt"})
    svp = {
        "claim_entry_id": "S1", "claim_tracking_id": "T1", "member_id": "PT-1001",
        "member_full_name": "James Carter", "dob": "1984-03-12", "visit_on": "2026-01-04",
        "proc_code_cpt": "99213", "dx_code_icd10": "I10", "claim_state": "Overpaid",
        "billed_amt": 20, "insurer_due_amt": 15, "member_due_amt": 5, "insurer_paid_amt": 17,
        "member_paid_amt": 9, "insurer_refund_amt": 1.2, "member_refund_amt": 2.3,
        "open_balance_amt": -2.5, "payer_name": "BlueCross BlueShield",
    }
    payload = {"provider_profile": {"provider_uid": "NPI-1"}, "claims_payload": [svp]}
    (inputs / "b.json").write_text(json.dumps(payload), encoding="utf-8")
    run_pipeline(inputs, outputs)
    patient, = read(outputs / PATIENT_VIEW_NAME)["patients"]
    claim = patient["claims"][-1]
    assert (claim["insurance_refund"], claim["patient_refund"], claim["net_paid"], claim["credit"]) == (1.2, 2.3, 22.5, 2.5)
    assert [entry["amount"] for entry in claim["payment_history"]] == [17, 9, -1.2, -2.3]
    expected = {"paid": 216, "refunded": 18.49, "net_paid": 197.51, "credits": 2.51, "remaining": 172.49}
    assert {key: patient["total_" + key] for key in expected} == expected
    summary = read(outputs / SUMMARY_NAME)
    for group in (summary["totals"], *summary["by_payer"], *summary["by_provider"]):
        assert {key: group[key] for key in expected} == expected
    assert check_recovery(inputs, outputs) == 0
    summary["totals"]["credits"] = 0
    (outputs / SUMMARY_NAME).write_text(json.dumps(summary), encoding="utf-8")
    assert check_recovery(inputs, outputs) == 1


@pytest.mark.parametrize("build", [build_billing_summary, build_patient_view])
def test_tampered_refunds_cannot_replace_reports(tmp_path: Path, build) -> None:
    source, target = tmp_path / "claims.json", tmp_path / "report.json"
    row = {**sample_row(), **SETTLED, "insurance_refund": 11, "patient_refund": 4}
    source.write_text(json.dumps({"consolidated_billing_entries": [row]}), encoding="utf-8")
    target.write_bytes(b"previous")
    with pytest.raises(BillingError, match="Invalid claim amounts"):
        build(source, target)
    assert target.read_bytes() == b"previous"


@pytest.mark.parametrize(("version", "fields"), [
    ("3.2", {"patient_refund": 0}), ("3.2", {"insurance_refund": 0}),
    ("3.1", {"patient_refund": 0}), ("3.0", {}), ("3.4", {}),
])
def test_versioned_batches_require_matching_fields(tmp_path: Path, version: str, fields: dict) -> None:
    row = {**sample_row(), "adjustment_amount": 0, "write_off_amount": 0, **fields}
    source = tmp_path / "claims.json"
    data = {"etl_summary": {"target_schema_version": version}, "consolidated_billing_entries": [row]}
    source.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="schema"):
        read_consolidated(source)


@pytest.mark.parametrize("metadata", [
    {"etl_summary": {}}, {"etl_summary": {"target_schema_version": None}}, {"generated_at_utc": "2026-01-01T00:00:00Z"},
])
def test_saved_batch_cannot_hide_missing_refund_with_invalid_version(tmp_path: Path, metadata: dict) -> None:
    row = {**sample_row(), "insurance_paid": 130.01, "patient_paid": 45, "patient_refund": 0,
           "adjustment_amount": 0, "write_off_amount": 0, "payment_status": "Complete", "remaining_balance": 0}
    source = tmp_path / "claims.json"
    data = {**metadata, "consolidated_billing_entries": [row]}
    source.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="schema"):
        read_consolidated(source)


def test_net_payer_totals_subtract_refunds_before_rounding() -> None:
    rows = [{"insurance_paid": 8_000_000_000, "insurance_refund": 0}] * 5000
    rows.append({"insurance_paid": 0.02, "insurance_refund": 0.01})
    assert payer_net_total(rows, "insurance_paid", "insurance_refund") == 40_000_000_000_000.01
    with pytest.raises(BillingError, match="losing cents"):
        payer_net_total(rows[:-1] + rows, "insurance_paid", "insurance_refund")
