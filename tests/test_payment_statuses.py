import json
from pathlib import Path

import pytest

from etl.billing_validators import DEFAULT_RECORD_VALIDATOR
from etl.build_patient_claims_view import build_patient_view
from etl.diagnostics import BillingError
from etl.paths import CONSOLIDATED_NAME, ERROR_NAME, PATIENT_VIEW_NAME
from etl.pipeline import run_pipeline
from etl.recovery import check_recovery
from tests.helpers import read, sample_row, write_rmg_file

PARTIAL = {"insurance_paid": 120, "remaining_balance": 55}
SETTLED = {"insurance_paid": 130, "patient_paid": 45, "remaining_balance": 0}
CREDIT = {"insurance_paid": 130, "patient_paid": 45.01, "remaining_balance": -0.01}
WRITTEN_OFF = {"write_off_amount": 175, "insurance_due": 0, "patient_responsibility": 0, "remaining_balance": 0}


@pytest.mark.parametrize(("status", "amounts"), [
    ("Unpaid", {}),
    ("Partially Paid", PARTIAL),
    ("Partially Paid", {"patient_paid": 0.01, "remaining_balance": 174.99}),
    ("Paid", SETTLED),
    ("Paid", {"adjustment_amount": -5, "insurance_due": 125, "insurance_paid": 125,
              "patient_paid": 45, "remaining_balance": 0}),
    ("Written Off", WRITTEN_OFF),
    ("Written Off", {"write_off_amount": 45, "patient_responsibility": 0,
                     "insurance_paid": 130, "remaining_balance": 0}),
    ("Overpaid", CREDIT),
    ("Overpaid", {**WRITTEN_OFF, "patient_paid": 10, "remaining_balance": -10}),
    ("Pending", PARTIAL),
    ("Complete", CREDIT),
])
def test_payment_status_agrees_with_net_charge_and_cash(status: str, amounts: dict) -> None:
    row = {**sample_row(), **amounts, "payment_status": f" {status.swapcase()} "}
    assert DEFAULT_RECORD_VALIDATOR.validate(row) == []


@pytest.mark.parametrize(("status", "amounts"), [
    ("Unpaid", PARTIAL),
    ("Unpaid", WRITTEN_OFF),
    ("Partially Paid", {}),
    ("Partially Paid", SETTLED),
    ("Partially Paid", {**SETTLED, "remaining_balance": 0.01}),
    ("Paid", WRITTEN_OFF),
    ("Paid", CREDIT),
    ("Paid", {**SETTLED, "patient_paid": 44.99}),
    ("Paid", {**SETTLED, "remaining_balance": 0.01}),
    ("Written Off", SETTLED),
    ("Written Off", {"write_off_amount": 5, "patient_responsibility": 40, "remaining_balance": 170}),
    ("Written Off", {**WRITTEN_OFF, "patient_paid": 0.01}),
    ("Overpaid", SETTLED),
    ("Overpaid", {**SETTLED, "remaining_balance": -0.01}),
    ("Overpaid", {**CREDIT, "remaining_balance": 0}),
])
def test_inconsistent_status_rejected_even_within_one_cent(status: str, amounts: dict) -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), **amounts, "payment_status": status})
    assert len(errors) == 1 and status in errors[0]


@pytest.mark.parametrize("status", [False, [], {}, "   ", "not paid", "private-patient-value"])
def test_invalid_status_does_not_echo_provider_text(status: object) -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), "payment_status": status})
    assert len(errors) == 1 and "Unknown payment_status" in errors[0]
    assert "private-patient-value" not in errors[0]


def test_replay_update_and_correction_keep_one_claim(tmp_path: Path) -> None:
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()

    def deliver(status: str, amounts: dict) -> dict:
        write_rmg_file(inputs / "a.json", {"payment_status": status, **amounts})
        run_pipeline(inputs, outputs)
        claim, = read(outputs / CONSOLIDATED_NAME)["consolidated_billing_entries"]
        return claim

    first = deliver("pending", {})
    assert first["payment_status"] == "Pending"
    assert deliver(" PENDING ", {})["record_version"] == 1
    assert deliver("Unpaid", {})["record_version"] == 2
    partial = deliver("parTIALLY paid", PARTIAL)
    assert partial["payment_status"] == "Partially Paid" and partial["record_version"] == 3
    assert deliver("Partially Paid", PARTIAL)["record_version"] == 3
    rejected = deliver("Paid", PARTIAL)
    assert rejected == {**partial, "has_rejected_update": True}
    assert check_recovery(inputs, outputs) == 0
    settled = deliver("PAID", SETTLED)
    assert settled["internal_billing_id"] == first["internal_billing_id"]
    assert settled["record_version"] == 4 and not settled["has_rejected_update"]
    assert read(outputs / ERROR_NAME)["erroneous_records"] == []
    assert read(outputs / PATIENT_VIEW_NAME)["patients"][0]["claims"][0]["claim_status"] == "Paid"
    assert check_recovery(inputs, outputs) == 0


def test_svp_status_validated_and_rechecked_on_stored_report(tmp_path: Path) -> None:
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()
    svp = {
        "claim_entry_id": "S1", "claim_tracking_id": "T1", "member_id": "P1",
        "dob": "1984-03-12", "visit_on": "2026-01-04", "proc_code_cpt": "99213",
        "dx_code_icd10": "I10", "claim_state": "WRITTEN OFF", "billed_amt": 20,
        "write_off_amt": 20, "insurer_due_amt": 0, "member_due_amt": 0,
        "insurer_paid_amt": 0, "member_paid_amt": 0, "open_balance_amt": 0,
    }
    (inputs / "a.json").write_text(json.dumps({"claims_payload": [svp]}), encoding="utf-8")
    run_pipeline(inputs, outputs)
    path = outputs / CONSOLIDATED_NAME
    data = read(path)
    claim, = data["consolidated_billing_entries"]
    assert claim["payment_status"] == "Written Off"
    assert check_recovery(inputs, outputs) == 0
    claim["payment_status"] = "Paid"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert check_recovery(inputs, outputs) == 1
    view = outputs / PATIENT_VIEW_NAME
    before = view.read_bytes()
    with pytest.raises(BillingError, match="payment_status"):
        build_patient_view(path, view)
    assert view.read_bytes() == before


def test_rejected_replays_keep_original_evidence_and_distinct_unknowns(tmp_path: Path) -> None:
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()
    for label in ("pAID", "paid", " PAID ", "Unrecognized", "Other"):
        write_rmg_file(inputs / "a.json", {"payment_status": label})
        run_pipeline(inputs, outputs)
    rejected = read(outputs / ERROR_NAME)["erroneous_records"]
    assert [entry["record"]["payment_status"] for entry in rejected] == ["pAID", "Unrecognized", "Other"]
    assert check_recovery(inputs, outputs) == 0
    write_rmg_file(inputs / "a.json", {"payment_status": "Paid", **SETTLED})
    run_pipeline(inputs, outputs)
    assert read(outputs / ERROR_NAME)["erroneous_records"] == []


@pytest.mark.parametrize(("status", "amounts"), [("Pending", {}), ("Complete", SETTLED), ("Paid", SETTLED)])
def test_saved_status_spelling_is_normalized_without_rewriting_inputs(
    tmp_path: Path, status: str, amounts: dict
) -> None:
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()
    write_rmg_file(inputs / "a.json", {"payment_status": status, **amounts})
    run_pipeline(inputs, outputs)
    path = outputs / CONSOLIDATED_NAME
    view = outputs / PATIENT_VIEW_NAME
    old_label = f" {status.swapcase()} "
    data = read(path)
    data["consolidated_billing_entries"][0]["payment_status"] = old_label
    path.write_text(json.dumps(data), encoding="utf-8")
    report = read(view)
    report["patients"][0]["claims"][0]["claim_status"] = old_label
    view.write_text(json.dumps(report), encoding="utf-8")
    before = path.read_bytes(), view.read_bytes()
    assert check_recovery(inputs, outputs) == 0
    assert (path.read_bytes(), view.read_bytes()) == before
    build_patient_view(path, view)
    assert read(view)["patients"][0]["claims"][0]["claim_status"] == status
    assert check_recovery(inputs, outputs) == 0
    write_rmg_file(inputs / "b.json", {"payment_status": status, **amounts})
    run_pipeline(inputs, outputs)
    assert read(path)["consolidated_billing_entries"][0]["record_version"] == 1


def test_recovery_respects_historical_status_spellings_but_detects_exact_duplicates(tmp_path: Path) -> None:
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()
    write_rmg_file(inputs / "a.json", {"payment_status": "COMPLETE"}, {"payment_status": "Complete"})
    run_pipeline(inputs, outputs)
    path = outputs / ERROR_NAME
    data = read(path)
    first, = data["erroneous_records"]
    second = {**first, "record": {**first["record"], "payment_status": "Complete"}}
    data["erroneous_records"].append(second)
    data["total_erroneous_records"] = 2
    path.write_text(json.dumps(data), encoding="utf-8")
    assert check_recovery(inputs, outputs) == 0
    second["record"]["payment_status"] = "COMPLETE"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert check_recovery(inputs, outputs) == 1
