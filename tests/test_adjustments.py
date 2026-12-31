import json
from pathlib import Path

import pytest

from etl.billing_validators import DEFAULT_RECORD_VALIDATOR
from etl.build_billing_summary import build_billing_summary
from etl.build_patient_claims_view import build_patient_view
from etl.diagnostics import BillingError
from etl.money import add_up, net_total
from etl.paths import CONSOLIDATED_NAME, ERROR_NAME, PATIENT_VIEW_NAME, SUMMARY_NAME
from etl.pipeline import run_pipeline
from etl.recovery import check_recovery
from tests.helpers import read, sample_row, write_rmg_file

ADJUSTED = {
    "adjustment_amount": -5.25, "write_off_amount": 10.50,
    "insurance_due": 114.25, "insurance_paid": 100, "patient_paid": 10, "remaining_balance": 49.25,
}


@pytest.mark.parametrize("change", [
    ADJUSTED,
    {"adjustment_amount": 5, "insurance_due": 135, "remaining_balance": 180},
    {"write_off_amount": 175, "insurance_due": 0, "patient_responsibility": 0,
     "remaining_balance": 0, "payment_status": "Complete"},
    {"adjustment_amount": 10, "write_off_amount": 10},
    {"adjustment_amount": -0.01},
])
def test_net_responsibility_and_balance(change: dict) -> None:
    assert DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), **change}) == []


@pytest.mark.parametrize("field", ["write_off_amount", "adjustment_amount"])
@pytest.mark.parametrize("invalid", [None, True, "0", [], {}, float("nan"), float("inf"), 0.001, 10**10])
def test_adjusted_amounts_require_valid_money(field: str, invalid: object) -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), field: invalid})
    assert any(field in reason for reason in errors)


@pytest.mark.parametrize(("change", "reason"), [
    ({"write_off_amount": -1, "adjustment_amount": -1}, "write_off_amount is negative"),
    ({"write_off_amount": 175.01, "insurance_due": 0, "patient_responsibility": 0,
      "remaining_balance": 0}, "net charge is negative"),
    ({"adjustment_amount": -0.02, "remaining_balance": 174.98}, "insurance_due plus"),
    ({"write_off_amount": 1, "insurance_due": 129}, "net charge minus payments"),
    ({**ADJUSTED, "payment_status": "Complete"}, "Complete"),
])
def test_adjusted_claims_still_have_to_reconcile(change: dict, reason: str) -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), **change})
    assert len(errors) == 1 and reason in errors[0]


def test_both_schemas_and_report_totals(tmp_path: Path) -> None:
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()
    write_rmg_file(inputs / "a.json", ADJUSTED)
    svp = {
        "claim_entry_id": "S1", "claim_tracking_id": "T1", "member_id": "PT-1001",
        "member_full_name": "James Carter", "dob": "1984-03-12", "visit_on": "2026-01-04",
        "proc_code_cpt": "99213", "dx_code_icd10": "I10", "claim_state": "Complete",
        "billed_amt": 20, "adjustment_amt": 2.50, "write_off_amt": 0.25,
        "insurer_due_amt": 20, "member_due_amt": 2.25, "insurer_paid_amt": 20,
        "member_paid_amt": 2.25, "open_balance_amt": 0, "payer_name": "BlueCross BlueShield",
    }
    payload = {"provider_profile": {"provider_uid": "NPI-1"}, "claims_payload": [svp]}
    (inputs / "b.json").write_text(json.dumps(payload), encoding="utf-8")
    run_pipeline(inputs, outputs)
    claims = read(outputs / CONSOLIDATED_NAME)["consolidated_billing_entries"]
    assert [(c["adjustment_amount"], c["write_off_amount"]) for c in claims] == [(-5.25, 10.5), (2.5, 0.25)]
    patient, = read(outputs / PATIENT_VIEW_NAME)["patients"]
    assert [c["net_charge"] for c in patient["claims"]] == [159.25, 22.25]
    assert patient["total_net_charged"] == 181.5
    assert (patient["total_adjustments"], patient["total_write_offs"]) == (-2.75, 10.75)
    assert (patient["total_paid"], patient["total_remaining"]) == (132.25, 49.25)
    summary = read(outputs / SUMMARY_NAME)
    expected = {"charged": 195, "adjustments": -2.75, "write_offs": 10.75, "net_charged": 181.5,
                "paid": 132.25, "net_paid": 132.25, "refunded": 0, "credits": 0, "remaining": 49.25, "claims": 2}
    assert summary["totals"] == expected
    for group in ("by_payer", "by_provider"):
        row, = summary[group]
        assert {key: row[key] for key in expected} == expected
    assert check_recovery(inputs, outputs) == 0


def test_versions_rejections_and_reversals(tmp_path: Path) -> None:
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()

    def deliver(change: dict) -> dict:
        write_rmg_file(inputs / "a.json", change)
        run_pipeline(inputs, outputs)
        return read(outputs / CONSOLIDATED_NAME)["consolidated_billing_entries"][0]

    assert deliver({})["record_version"] == 1
    assert deliver({"adjustment_amount": 0.0, "write_off_amount": 0})["record_version"] == 1
    assert deliver({"adjustment_amount": 10, "write_off_amount": 10})["record_version"] == 2
    assert deliver(ADJUSTED)["record_version"] == 3
    assert deliver(ADJUSTED)["record_version"] == 3
    flagged = deliver({**ADJUSTED, "write_off_amount": None})
    assert flagged["record_version"] == 3 and flagged["has_rejected_update"]
    assert flagged["write_off_amount"] == 10.50
    assert read(outputs / ERROR_NAME)["erroneous_records"][0]["record"]["write_off_amount"] is None
    assert check_recovery(inputs, outputs) == 0
    corrected = deliver({})
    assert corrected["record_version"] == 4 and not corrected["has_rejected_update"]
    assert corrected["write_off_amount"] == corrected["adjustment_amount"] == 0
    assert read(outputs / ERROR_NAME)["erroneous_records"] == []


@pytest.mark.parametrize("version", ["3.0", "3.1", "3.2"])
def test_legacy_batch_recovers_and_upgrades_without_version_change(tmp_path: Path, version: str) -> None:
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()
    write_rmg_file(inputs / "a.json", {})
    run_pipeline(inputs, outputs)
    fields = {"payment_history", "total_transactions"}
    if version != "3.2":
        fields.update({
            "insurance_refund", "patient_refund", "net_paid", "credit", "refunded", "credits",
            "total_refunded", "total_net_paid", "total_credits",
        })
    if version == "3.0":
        fields.update({
            "adjustment_amount", "write_off_amount", "net_charge", "adjustments", "write_offs", "net_charged",
            "total_adjustments", "total_write_offs", "total_net_charged",
        })
    for name in (CONSOLIDATED_NAME, PATIENT_VIEW_NAME, SUMMARY_NAME):
        path = outputs / name
        data = json.loads(path.read_text(encoding="utf-8"),
                          object_hook=lambda row: {k: v for k, v in row.items() if k not in fields})
        if name == CONSOLIDATED_NAME:
            data["etl_summary"]["target_schema_version"] = version
        path.write_text(json.dumps(data), encoding="utf-8")
    assert check_recovery(inputs, outputs) == 0
    write_rmg_file(inputs / "next.json", {})
    run_pipeline(inputs, outputs)
    data = read(outputs / CONSOLIDATED_NAME)
    assert data["etl_summary"]["target_schema_version"] == "3.5"
    assert data["consolidated_billing_entries"][0]["record_version"] == 1
    assert check_recovery(inputs, outputs) == 0
    del data["consolidated_billing_entries"][0]["write_off_amount"]
    (outputs / CONSOLIDATED_NAME).write_text(json.dumps(data), encoding="utf-8")
    assert check_recovery(inputs, outputs) == 1


@pytest.mark.parametrize("token", ["1.00000000000000001", "-1e-400", "9999999999.9900001"])
def test_fractional_cents_survive_as_evidence_on_rejected_inputs(tmp_path: Path, token: str) -> None:
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()
    path = inputs / "a.json"
    write_rmg_file(path, {"write_off_amount": "amount"})
    path.write_bytes(path.read_bytes().replace(b'"amount"', token.encode()))
    run_pipeline(inputs, outputs)
    rejected, = read(outputs / ERROR_NAME)["erroneous_records"]
    assert rejected["record"]["write_off_amount"] == token
    assert "write_off_amount" in rejected["errors"][0]


@pytest.mark.parametrize("build", [build_patient_view, build_billing_summary])
@pytest.mark.parametrize("change", [
    {"insurance_paid": "3"}, {"charge_amount": None},
    {"adjustment_amount": 1, "insurance_due": 131, "remaining_balance": 176, "payment_status": "Complete"},
])
def test_standalone_reports_preserve_previous_results_on_invalid_amounts(tmp_path: Path, build, change: dict) -> None:
    source, target = tmp_path / "claims.json", tmp_path / "report.json"
    data = {"consolidated_billing_entries": [{**sample_row(), **change}]}
    source.write_text(json.dumps(data), encoding="utf-8")
    target.write_bytes(b"previous")
    with pytest.raises(BillingError, match="Invalid claim amounts"):
        build(source, target)
    assert target.read_bytes() == b"previous"


def test_aggregate_that_would_lose_a_cent_stops_reporting() -> None:
    rows = [{"charge_amount": 0, "adjustment_amount": 9999999999.99}] * 10001
    with pytest.raises(BillingError, match="losing cents"):
        net_total(rows)
    with pytest.raises(BillingError, match="losing cents"):
        add_up(rows, "adjustment_amount")
