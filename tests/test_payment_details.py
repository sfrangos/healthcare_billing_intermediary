import json
from pathlib import Path

import pytest

from etl.build_billing_summary import build_billing_summary
from etl.build_patient_claims_view import build_patient_view
from etl.diagnostics import BillingError
from etl.etl_merge_medical_billing import build_consolidated
from etl.json_files import read_consolidated
from etl.paths import CONSOLIDATED_NAME, ERROR_NAME, PATIENT_VIEW_NAME, SUMMARY_NAME
from etl.pipeline import run_pipeline
from etl.recovery import check_recovery
from tests.helpers import read, write_rmg_file

PAID = {"insurance_paid": 100, "patient_paid": 5, "remaining_balance": 70}
REFUNDED = {"insurance_paid": 140, "patient_paid": 50, "insurance_refund": 10, "patient_refund": 5,
            "remaining_balance": 0, "payment_status": "Paid"}
DETAILS = {
    "insurance_payment_method": "EFT", "patient_payment_method": "credit card",
    "insurance_refund_method": "ACH", "patient_refund_method": "Check",
    "insurance_payment_date": "2026-01-05", "insurance_payment_reference": "00017",
    "patient_payment_date": "2026-01-06", "patient_payment_reference": "A&B",
    "insurance_refund_date": "2026-01-07", "insurance_refund_reference": "R-1",
    "patient_refund_date": "2026-01-08", "patient_refund_reference": "R-2",
}


def deliver(root: Path, filename: str, *rows: dict) -> dict:
    inputs, outputs = root / "in", root / "out"
    inputs.mkdir(exist_ok=True)
    write_rmg_file(inputs / filename, *rows)
    run_pipeline(inputs, outputs)
    return read(outputs / CONSOLIDATED_NAME)["consolidated_billing_entries"][0]


@pytest.mark.parametrize("schema", ["rmg", "svp"])
def test_independent_payment_and_refund_details(tmp_path: Path, schema: str) -> None:
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    if schema == "rmg":
        claim = deliver(tmp_path, "a.json", {**REFUNDED, **DETAILS})
    else:
        inputs.mkdir()
        row = {
            "claim_entry_id": "S1", "claim_tracking_id": "T1", "member_id": "P1",
            "dob": "1984-03-12", "visit_on": "2026-01-04", "proc_code_cpt": "99213",
            "dx_code_icd10": "I10", "claim_state": "Paid", "billed_amt": 175,
            "insurer_due_amt": 130, "member_due_amt": 45, "insurer_paid_amt": 140, "member_paid_amt": 50,
            "insurer_refund_amt": 10, "member_refund_amt": 5, "open_balance_amt": 0,
            "insurer_payment_method": "eft", "member_payment_method": "Credit Card",
            "insurer_refund_method": "ach", "member_refund_method": "Check",
            "insurer_payment_date": "2026-01-05", "insurer_payment_reference": "00017",
            "member_payment_date": "2026-01-06", "member_payment_reference": "A&B",
            "insurer_refund_date": "2026-01-07", "insurer_refund_reference": "R-1",
            "member_refund_date": "2026-01-08", "member_refund_reference": "R-2",
        }
        (inputs / "a.json").write_text(json.dumps({"claims_payload": [row]}), encoding="utf-8")
        run_pipeline(inputs, outputs)
        claim, = read(outputs / CONSOLIDATED_NAME)["consolidated_billing_entries"]
    history = claim["payment_history"]
    assert [(e["payer"], e["kind"], e["transaction_date"], e["reference"]) for e in history] == [
        ("Insurer", "Payment", "2026-01-05", "00017"), ("Patient", "Payment", "2026-01-06", "A&B"),
        ("Insurer", "Refund", "2026-01-07", "R-1"), ("Patient", "Refund", "2026-01-08", "R-2"),
    ]
    assert [e["payment_method"] for e in history] == ["EFT", "Credit Card", "ACH", "Check"]
    assert "payment_details" not in claim
    assert read(outputs / PATIENT_VIEW_NAME)["patients"][0]["claims"][0]["payment_history"] == history
    assert read(outputs / SUMMARY_NAME)["totals"]["net_paid"] == 175
    assert check_recovery(inputs, outputs) == 0


def test_correct_only_latest_match_and_preserve_unmentioned_fields(tmp_path: Path) -> None:
    first = {**PAID, "insurance_payment_reference": "first", "patient_payment_reference": "other"}
    second = {**REFUNDED, **DETAILS}
    saved = deliver(tmp_path, "original.json", first, second)
    original = saved["payment_history"]
    totals = read(tmp_path / "out" / SUMMARY_NAME)["totals"]
    correction = {**REFUNDED, "insurance_payment_reference": "corrected", "patient_refund_date": "2026-01-09"}
    row = deliver(tmp_path, "correction.json", correction)
    assert row["record_version"] == 3
    expected = original.copy()
    expected[2] = {**original[2], "reference": "corrected"}
    expected[5] = {**original[5], "transaction_date": "2026-01-09"}
    assert row["payment_history"] == expected
    for update in (correction, REFUNDED, {**REFUNDED, "insurance_payment_reference": None}):
        replay = deliver(tmp_path, "replay.json", update)
        assert replay["record_version"] == 3
        assert replay["payment_history"] == expected
    assert read(tmp_path / "out" / SUMMARY_NAME)["totals"] == totals
    assert check_recovery(tmp_path / "in", tmp_path / "out") == 0


def test_mixed_update_and_reversals_do_not_copy_details_forward(tmp_path: Path) -> None:
    before = deliver(tmp_path, "a.json", {**PAID, "insurance_payment_date": "2026-01-04",
                                         "insurance_payment_reference": "old"})
    changed = {**PAID, "insurance_paid": 111, "remaining_balance": 59,
               "insurance_payment_reference": "new", "patient_payment_date": "2026-01-12"}
    row = deliver(tmp_path, "b.json", changed)
    assert row["record_version"] == 2
    previous, patient, latest = row["payment_history"]
    assert previous == before["payment_history"][0]
    assert patient == {**before["payment_history"][1], "transaction_date": "2026-01-12"}
    assert (latest["amount"], latest["transaction_date"], latest["reference"]) == (11, None, "new")
    reversed_row = deliver(tmp_path, "c.json", {"patient_payment_reference": "void"})
    insurer, patient = reversed_row["payment_history"][-2:]
    assert (insurer["amount"], insurer["reference"], insurer["transaction_date"]) == (-111, None, None)
    assert (patient["amount"], patient["reference"], patient["transaction_date"]) == (-5, "void", None)
    corrected = deliver(tmp_path, "d.json", {"patient_payment_date": "2026-01-13"})
    assert corrected["payment_history"][-1] == {**patient, "transaction_date": "2026-01-13"}


@pytest.mark.parametrize("bad", [
    {"insurance_payment_date": value}
    for value in ("2025-02-29", "2026-1-04", "20260104", "2026-01-05T00:00:00Z", "9999-01-01", True, 1, [], {})
] + [
    {"patient_payment_reference": value}
    for value in ("", "  ", "private\nvalue", "bad\x00ref", False, 123, 1.5, {}, [])
] + [
    {"insurance_refund_date": "2026-01-15"}, {"patient_refund_reference": "no refund"},
])
def test_invalid_or_unmatched_details_reject_the_whole_update(tmp_path: Path, bad: dict) -> None:
    first = deliver(tmp_path, "a.json", PAID)
    invalid = {**PAID, "insurance_payment_reference": "private", **bad}
    row = deliver(tmp_path, "b.json", invalid)
    assert row == {**first, "has_rejected_update": True}
    rejected, = read(tmp_path / "out" / ERROR_NAME)["erroneous_records"]
    assert "private" not in str(rejected["errors"])
    assert rejected["record"]["payment_details"]["insurance_paid"]["reference"] == "private"
    assert check_recovery(tmp_path / "in", tmp_path / "out") == 0


@pytest.mark.parametrize("token", ["1e-400", "1.00000000000000001", "NaN", "Infinity"])
def test_numeric_token_cannot_become_a_reference(tmp_path: Path, token: str) -> None:
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()
    path = inputs / "a.json"
    write_rmg_file(path, {**PAID, "patient_payment_reference": "token"})
    path.write_bytes(path.read_bytes().replace(b'"token"', token.encode()))
    run_pipeline(inputs, outputs)
    rejected, = read(outputs / ERROR_NAME)["erroneous_records"]
    assert "reference" in rejected["errors"][0]


@pytest.mark.parametrize(("field", "value"), [
    ("transaction_date", "2026-02-30"), ("transaction_date", True), ("transaction_date", "9999-01-01"),
    ("reference", 10), ("reference", "private\ntext"), ("reference", []), ("reference", " "),
])
def test_invalid_saved_details_block_recovery_and_reports(tmp_path: Path, field: str, value: object) -> None:
    deliver(tmp_path, "a.json", PAID)
    outputs = tmp_path / "out"
    path = outputs / CONSOLIDATED_NAME
    data = read(path)
    data["consolidated_billing_entries"][0]["payment_history"][0][field] = value
    path.write_text(json.dumps(data), encoding="utf-8")
    for build, name in ((build_patient_view, PATIENT_VIEW_NAME), (build_billing_summary, SUMMARY_NAME)):
        target = outputs / name
        before = target.read_bytes()
        with pytest.raises(BillingError, match="history") as exc:
            build(path, target)
        assert "private" not in str(exc.value)
        assert target.read_bytes() == before
    assert check_recovery(tmp_path / "in", outputs) == 1


def test_upgrade_33_preserves_ids_without_guessing_dates(tmp_path: Path) -> None:
    outputs = tmp_path / "out"
    first = deliver(tmp_path, "a.json", PAID)
    for name in (CONSOLIDATED_NAME, PATIENT_VIEW_NAME):
        path = outputs / name
        data = read(path)
        if name == CONSOLIDATED_NAME:
            data["etl_summary"]["target_schema_version"] = "3.3"
            row = data["consolidated_billing_entries"][0]
        else:
            row = data["patients"][0]["claims"][0]
        for entry in row["payment_history"]:
            del entry["transaction_date"], entry["reference"], entry["payment_method"]
        path.write_text(json.dumps(data), encoding="utf-8")
    assert check_recovery(tmp_path / "in", outputs) == 0
    row = deliver(tmp_path, "b.json", PAID)
    assert row["record_version"] == 1 and row["payment_history"] == first["payment_history"]
    assert all(e["transaction_date"] is e["reference"] is None for e in row["payment_history"])
    data = read(outputs / CONSOLIDATED_NAME)
    assert data["etl_summary"]["target_schema_version"] == "3.5"
    del data["consolidated_billing_entries"][0]["payment_history"][0]["reference"]
    (outputs / CONSOLIDATED_NAME).write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(BillingError, match="history"):
        read_consolidated(outputs / CONSOLIDATED_NAME)


def test_detail_correction_cannot_publish_an_out_of_range_version(tmp_path: Path) -> None:
    deliver(tmp_path, "a.json", PAID)
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    path = outputs / CONSOLIDATED_NAME
    data = read(path)
    data["consolidated_billing_entries"][0]["record_version"] = 2**31 - 1
    path.write_text(json.dumps(data), encoding="utf-8")
    before = path.read_bytes()
    write_rmg_file(inputs / "b.json", {**PAID, "patient_payment_reference": "new"})
    with pytest.raises(BillingError, match="version"):
        build_consolidated(inputs, outputs)
    assert path.read_bytes() == before
    assert (inputs / "b.json").is_file()


def test_references_preserve_spaces_and_need_not_be_unique(tmp_path: Path) -> None:
    row = deliver(tmp_path, "a.json", {**PAID, "insurance_payment_reference": "AB  12",
                                      "patient_payment_reference": "AB 12"})
    assert [e["reference"] for e in row["payment_history"]] == ["AB  12", "AB 12"]
    same = deliver(tmp_path, "b.json", {**PAID, "patient_payment_reference": "AB  12"})
    assert [e["reference"] for e in same["payment_history"]] == ["AB  12", "AB  12"]
    assert same["record_version"] == 2
    assert len({e["transaction_id"] for e in same["payment_history"]}) == 2


def test_future_schema_details_in_33_cannot_bypass_validation(tmp_path: Path) -> None:
    deliver(tmp_path, "a.json", {**PAID, "insurance_payment_reference": "00007"})
    path = tmp_path / "out" / CONSOLIDATED_NAME
    data = read(path)
    data["etl_summary"]["target_schema_version"] = "3.3"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(BillingError, match="history"):
        read_consolidated(path)


def test_multiple_invalid_payment_details_are_all_reported(tmp_path: Path) -> None:
    deliver(tmp_path, "a.json", PAID)
    invalid = {
        **PAID,
        "insurance_payment_date": "9999-01-01",
        "insurance_payment_reference": "bad\nref",
        "insurance_payment_method": "unsupported-method",
        "patient_refund_reference": "no-refund",
    }
    deliver(tmp_path, "b.json", invalid)
    rejected, = read(tmp_path / "out" / ERROR_NAME)["erroneous_records"]
    joined = " | ".join(rejected["errors"])
    assert "Insurer payment method" in joined
    assert "Insurer payment date" in joined
    assert "Insurer payment reference" in joined
    assert "No matching transaction for Patient refund" in joined
    assert "unsupported-method" not in joined and "bad\nref" not in joined
