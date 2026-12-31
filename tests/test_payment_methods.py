import json
from pathlib import Path

import pytest

from etl.build_billing_summary import build_billing_summary
from etl.build_patient_claims_view import build_patient_view
from etl.diagnostics import BillingError
from etl.json_files import read_consolidated
from etl.paths import CONSOLIDATED_NAME, ERROR_NAME, PATIENT_VIEW_NAME, SUMMARY_NAME
from etl.pipeline import run_pipeline
from etl.recovery import check_recovery
from tests.helpers import read, write_rmg_file

PAID = {"patient_paid": 20, "remaining_balance": 155}


def deliver(root: Path, name: str, *rows: dict) -> dict:
    inputs, outputs = root / "in", root / "out"
    inputs.mkdir(exist_ok=True)
    write_rmg_file(inputs / name, *rows)
    run_pipeline(inputs, outputs)
    return read(outputs / CONSOLIDATED_NAME)["consolidated_billing_entries"][0]


@pytest.mark.parametrize("method", [
    "Cash", "Check", "Credit Card", "Debit Card", "ACH", "EFT", "Wire Transfer", "Digital Wallet", "Other",
])
def test_method_spelling_and_replay(tmp_path: Path, method: str) -> None:
    row = deliver(tmp_path, "a.json", {**PAID, "patient_payment_method": f" {method.swapcase()} "})
    entry, = row["payment_history"]
    assert entry["payment_method"] == method
    for change in ({"patient_payment_method": method}, {}, {"patient_payment_method": None}):
        replay = deliver(tmp_path, "b.json", {**PAID, **change})
        assert replay["record_version"] == 1
        assert replay["payment_history"] == [entry]


def test_method_correction_targets_latest_without_changing_provenance(tmp_path: Path) -> None:
    first = {**PAID, "patient_payment_method": "Cash"}
    second = {"patient_paid": 30, "remaining_balance": 145, "patient_payment_date": "2026-01-12",
              "patient_payment_reference": "000123"}
    row = deliver(tmp_path, "a.json", first, second)
    before, latest = row["payment_history"]
    assert latest["payment_method"] is None
    totals = read(tmp_path / "out" / SUMMARY_NAME)["totals"]
    correction = {"patient_paid": 30, "remaining_balance": 145, "patient_payment_method": "Check"}
    fixed = deliver(tmp_path, "b.json", correction)
    assert fixed["record_version"] == 3
    assert fixed["payment_history"] == [before, {**latest, "payment_method": "Check"}]
    assert read(tmp_path / "out" / SUMMARY_NAME)["totals"] == totals
    reversal = deliver(tmp_path, "c.json", {"patient_payment_method": "OTHER"})
    assert reversal["payment_history"][-1]["payment_method"] == "Other"
    assert reversal["payment_history"][-1]["amount"] == -30
    assert check_recovery(tmp_path / "in", tmp_path / "out") == 0


def test_new_refund_does_not_inherit_an_earlier_method(tmp_path: Path) -> None:
    first = {"insurance_paid": 140, "patient_paid": 45, "insurance_refund": 5, "remaining_balance": -5,
             "insurance_payment_method": "Wire Transfer", "insurance_refund_method": "EFT"}
    second = {"insurance_paid": 140, "patient_paid": 45, "insurance_refund": 10, "remaining_balance": 0}
    row = deliver(tmp_path, "a.json", first, second)
    assert [e["payment_method"] for e in row["payment_history"]] == ["Wire Transfer", None, "EFT", None]
    updated = deliver(tmp_path, "b.json", {**second, "insurance_refund_method": "Check"})
    assert updated["payment_history"][:-1] == row["payment_history"][:-1]
    assert updated["payment_history"][-1] == {**row["payment_history"][-1], "payment_method": "Check"}


@pytest.mark.parametrize("value", ["", " ", "private-value", "Cash\x00", "Missing", True, 0, 1.25, [], {}])
def test_invalid_method_rejects_whole_update_without_echo(tmp_path: Path, value: object) -> None:
    original = deliver(tmp_path, "a.json", PAID)
    invalid = {"insurance_paid": 10, "patient_paid": 20, "remaining_balance": 145,
               "insurance_payment_method": "ACH", "patient_payment_method": value}
    rejected = deliver(tmp_path, "b.json", invalid)
    assert rejected == {**original, "has_rejected_update": True}
    reason, = read(tmp_path / "out" / ERROR_NAME)["erroneous_records"][0]["errors"]
    assert "method" in reason and "private-value" not in reason
    assert check_recovery(tmp_path / "in", tmp_path / "out") == 0
    fixed = deliver(tmp_path, "c.json", {**invalid, "patient_payment_method": "Cash"})
    assert not fixed["has_rejected_update"]
    assert [e["payment_method"] for e in fixed["payment_history"]] == ["Cash", "ACH"]


@pytest.mark.parametrize("field", ["insurance_payment_method", "patient_refund_method", "insurance_refund_method"])
def test_unmatched_method_cannot_attach_to_another_transaction(tmp_path: Path, field: str) -> None:
    original = deliver(tmp_path, "a.json", PAID)
    rejected = deliver(tmp_path, "b.json", {**PAID, field: "ACH"})
    assert rejected == {**original, "has_rejected_update": True}
    reason, = read(tmp_path / "out" / ERROR_NAME)["erroneous_records"][0]["errors"]
    assert "No matching transaction" in reason


@pytest.mark.parametrize("damage", ["missing", "noncanonical", "invalid", "old-version"])
def test_bad_stored_method_blocks_reports_and_recovery(tmp_path: Path, damage: str) -> None:
    deliver(tmp_path, "a.json", {**PAID, "patient_payment_method": "Cash"})
    outputs = tmp_path / "out"
    path = outputs / CONSOLIDATED_NAME
    data = read(path)
    entry = data["consolidated_billing_entries"][0]["payment_history"][0]
    if damage == "missing":
        del entry["payment_method"]
    elif damage == "old-version":
        data["etl_summary"]["target_schema_version"] = "3.4"
    else:
        entry["payment_method"] = "cash" if damage == "noncanonical" else "private-value"
    path.write_text(json.dumps(data), encoding="utf-8")
    for build, name in ((build_patient_view, PATIENT_VIEW_NAME), (build_billing_summary, SUMMARY_NAME)):
        target = outputs / name
        before = target.read_bytes()
        with pytest.raises(BillingError, match="history") as exc:
            build(path, target)
        assert "private-value" not in str(exc.value)
        assert target.read_bytes() == before
    assert check_recovery(tmp_path / "in", outputs) == 1


def test_legacy_34_recovery_and_method_backfill(tmp_path: Path) -> None:
    outputs = tmp_path / "out"
    original = deliver(tmp_path, "a.json", {**PAID, "patient_payment_reference": "00017",
                                           "patient_payment_date": "2026-01-20"})
    for name in (CONSOLIDATED_NAME, PATIENT_VIEW_NAME):
        path = outputs / name
        data = read(path)
        if name == CONSOLIDATED_NAME:
            data["etl_summary"]["target_schema_version"] = "3.4"
            row = data["consolidated_billing_entries"][0]
        else:
            row = data["patients"][0]["claims"][0]
        del row["payment_history"][0]["payment_method"]
        path.write_text(json.dumps(data), encoding="utf-8")
    assert check_recovery(tmp_path / "in", outputs) == 0
    old, = read_consolidated(outputs / CONSOLIDATED_NAME)["consolidated_billing_entries"]
    assert old["payment_history"] == original["payment_history"]
    updated = deliver(tmp_path, "b.json", {**PAID, "patient_payment_method": "Debit Card"})
    assert updated["payment_history"] == [{**original["payment_history"][0], "payment_method": "Debit Card"}]
    assert check_recovery(tmp_path / "in", outputs) == 0


def test_rejected_method_replays_keep_first_evidence_and_distinct_invalid_values(tmp_path: Path) -> None:
    original = deliver(tmp_path, "a.json", PAID)
    for label in (" CaSh ", "cash", "CASH", "Unknown A", "Unknown B"):
        row = deliver(tmp_path, "b.json", {**PAID, "patient_refund_method": label})
        assert row == {**original, "has_rejected_update": True}
    outputs = tmp_path / "out"
    rejected = read(outputs / ERROR_NAME)["erroneous_records"]
    assert [e["record"]["payment_details"]["patient_refund"]["payment_method"] for e in rejected] == [
        " CaSh ", "Unknown A", "Unknown B",
    ]
    assert check_recovery(tmp_path / "in", outputs) == 0
    assert deliver(tmp_path, "c.json", PAID)["record_version"] == 1
    assert read(outputs / ERROR_NAME)["erroneous_records"] == []


def test_recovery_detects_changed_method_in_patient_report(tmp_path: Path) -> None:
    deliver(tmp_path, "a.json", {**PAID, "patient_payment_method": "Cash"})
    outputs = tmp_path / "out"
    report = outputs / PATIENT_VIEW_NAME
    data = read(report)
    data["patients"][0]["claims"][0]["payment_history"][0]["payment_method"] = "Check"
    report.write_text(json.dumps(data), encoding="utf-8")
    assert check_recovery(tmp_path / "in", outputs) == 1
    build_patient_view(outputs / CONSOLIDATED_NAME, report)
    assert check_recovery(tmp_path / "in", outputs) == 0
