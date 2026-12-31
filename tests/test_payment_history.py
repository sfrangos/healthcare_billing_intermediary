import json
from decimal import Decimal
from pathlib import Path

import pytest

from etl.build_billing_summary import build_billing_summary
from etl.build_patient_claims_view import build_patient_view
from etl.claim_ledger import ClaimLedger
from etl.diagnostics import BillingError
from etl.json_files import read_consolidated
from etl.paths import CONSOLIDATED_NAME, ERROR_NAME, PATIENT_VIEW_NAME, SUMMARY_NAME
from etl.pipeline import run_pipeline
from etl.recovery import check_recovery
from tests.helpers import read, write_rmg_file

FIRST = {"insurance_paid": 100.01, "patient_paid": 10, "remaining_balance": 64.99}
CREDIT = {"insurance_paid": 140, "patient_paid": 50, "remaining_balance": -15}
REFUND = {**CREDIT, "insurance_refund": 10, "patient_refund": 4.99, "remaining_balance": -0.01}


def deliver(root: Path, filename: str, *rows: dict) -> dict:
    inputs, outputs = root / "in", root / "out"
    inputs.mkdir(exist_ok=True)
    write_rmg_file(inputs / filename, *rows)
    run_pipeline(inputs, outputs)
    return read(outputs / CONSOLIDATED_NAME)["consolidated_billing_entries"][0]


def test_history_follows_cash_and_keeps_original_provenance(tmp_path: Path) -> None:
    first = deliver(tmp_path, "first.json", FIRST)
    again = deliver(tmp_path, "renamed.json", {**FIRST, "patient_paid": 10.0})
    assert again["record_version"] == 1
    assert again["payment_history"] == first["payment_history"]
    update = deliver(tmp_path, "second.json", CREDIT, REFUND)
    history = update["payment_history"]
    assert [(e["record_version"], e["payer"], e["kind"], e["amount"]) for e in history] == [
        (1, "Insurer", "Payment", 100.01), (1, "Patient", "Payment", 10),
        (2, "Insurer", "Payment", 39.99), (2, "Patient", "Payment", 40),
        (3, "Insurer", "Refund", -10), (3, "Patient", "Refund", -4.99),
    ]
    assert [e["opening_balance"] for e in history] == [True, True, False, False, False, False]
    assert [e["source_file"] for e in history] == ["first.json"] * 2 + ["second.json"] * 4
    assert len({e["transaction_id"] for e in history}) == 6
    assert sum(Decimal(str(e["amount"])) for e in history) == Decimal("175.01")
    outputs = tmp_path / "out"
    assert read(outputs / CONSOLIDATED_NAME)["etl_summary"]["total_transactions"] == 6
    assert read(outputs / PATIENT_VIEW_NAME)["patients"][0]["claims"][0]["payment_history"] == history
    assert read(outputs / SUMMARY_NAME)["totals"]["net_paid"] == 175.01
    assert check_recovery(tmp_path / "in", outputs) == 0


def test_zero_opening_non_cash_changes_rejection_and_reversal(tmp_path: Path) -> None:
    assert deliver(tmp_path, "empty.json", {})["payment_history"] == []
    row = deliver(tmp_path, "paid.json", REFUND)
    assert all(not e["opening_balance"] for e in row["payment_history"])
    assert [e["amount"] for e in row["payment_history"]] == [140, 50, -10, -4.99]
    changed = deliver(tmp_path, "status.json", {**REFUND, "payment_status": "Overpaid"})
    assert changed["record_version"] == 3
    assert changed["payment_history"] == row["payment_history"]
    bad = deliver(tmp_path, "bad.json", {**REFUND, "insurance_refund": 11})
    assert bad["has_rejected_update"] and bad["payment_history"] == row["payment_history"]
    assert "payment_history" not in read(tmp_path / "out" / ERROR_NAME)["erroneous_records"][0]["record"]
    corrected = deliver(tmp_path, "correction.json", {})
    assert not corrected["has_rejected_update"]
    history = corrected["payment_history"]
    assert [e["amount"] for e in history[4:]] == [-140, -50, 10, 4.99]
    assert {e["record_version"] for e in history[4:]} == {4}
    assert check_recovery(tmp_path / "in", tmp_path / "out") == 0


def test_stable_ids_for_rebuild_and_distinct_claims(tmp_path: Path) -> None:
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()
    write_rmg_file(inputs / "a.json", FIRST, {**FIRST, "claim_lifecycle_id": "other"})
    write_rmg_file(inputs / "b.json", {**FIRST, "insurance_paid": 100, "patient_paid": 10.01})
    run_pipeline(inputs, outputs, keep_input=True)
    before = read(outputs / CONSOLIDATED_NAME)["consolidated_billing_entries"]
    assert [e["amount"] for e in before[0]["payment_history"]][-2:] == [-0.01, 0.01]
    assert len({e["transaction_id"] for row in before for e in row["payment_history"]}) == 6
    run_pipeline(inputs, outputs, rebuild=True, keep_input=True)
    assert read(outputs / CONSOLIDATED_NAME)["consolidated_billing_entries"] == before


def test_legacy_openings_start_at_last_known_version(tmp_path: Path) -> None:
    outputs = tmp_path / "out"
    deliver(tmp_path, "original.json", FIRST, REFUND)
    path = outputs / CONSOLIDATED_NAME
    data = read(path)
    data["etl_summary"]["target_schema_version"] = "3.2"
    del data["etl_summary"]["total_transactions"]
    del data["consolidated_billing_entries"][0]["payment_history"]
    path.write_text(json.dumps(data), encoding="utf-8")
    opening = read_consolidated(path)["consolidated_billing_entries"][0]["payment_history"]
    assert [e["amount"] for e in opening] == [140, 50, -10, -4.99]
    assert all(e["opening_balance"] and e["record_version"] == 2 for e in opening)
    row = deliver(tmp_path, "refund.json", {**REFUND, "patient_refund": 5, "remaining_balance": 0})
    assert row["payment_history"][:-1] == opening
    last = row["payment_history"][-1]
    assert (last["record_version"], last["amount"], last["opening_balance"]) == (3, -0.01, False)
    assert check_recovery(tmp_path / "in", outputs) == 0


@pytest.mark.parametrize(("key", "value"), [
    ("amount", True), ("amount", 0), ("amount", "100.01"), ("amount", 100.011), ("amount", 100),
    ("kind", "Adjustment"), ("payer", "Patient"), ("source_file", "private-name.json"),
    ("source_file", None), ("record_version", True), ("record_version", 2), ("opening_balance", 1),
    ("opening_balance", False), ("transaction_id", "different"), ("unexpected", "private-name"),
])
def test_bad_transaction_blocks_reports_and_recovery(tmp_path: Path, key: str, value: object) -> None:
    deliver(tmp_path, "a.json", FIRST)
    outputs = tmp_path / "out"
    path = outputs / CONSOLIDATED_NAME
    data = read(path)
    data["consolidated_billing_entries"][0]["payment_history"][0][key] = value
    path.write_text(json.dumps(data), encoding="utf-8")
    for build, name in ((build_patient_view, PATIENT_VIEW_NAME), (build_billing_summary, SUMMARY_NAME)):
        target = outputs / name
        before = target.read_bytes()
        with pytest.raises(BillingError, match="history") as exc:
            build(path, target)
        assert "private-name" not in str(exc.value)
        assert target.read_bytes() == before
    assert check_recovery(tmp_path / "in", outputs) == 1


@pytest.mark.parametrize("damage", ["missing", "empty", "duplicate", "order", "count", "offset", "null"])
def test_inconsistent_saved_history_blocks_append(tmp_path: Path, damage: str) -> None:
    deliver(tmp_path, "a.json", FIRST, CREDIT)
    outputs = tmp_path / "out"
    path = outputs / CONSOLIDATED_NAME
    data = read(path)
    row = data["consolidated_billing_entries"][0]
    history = row["payment_history"]
    if damage == "missing":
        del row["payment_history"]
    elif damage == "empty":
        row["payment_history"] = []
    elif damage == "duplicate":
        history.append(history[-1])
    elif damage == "order":
        history.reverse()
    elif damage == "count":
        data["etl_summary"]["total_transactions"] = True
    elif damage == "offset":
        row["insurance_paid"] -= 1
        row["patient_paid"] += 1
    else:
        row["payment_history"] = None
    path.write_text(json.dumps(data), encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(BillingError, match="history"):
        deliver(tmp_path, "next.json", REFUND)
    assert path.read_bytes() == before
    assert (tmp_path / "in" / "next.json").is_file()


def test_later_update_does_not_mutate_an_earlier_snapshot(tmp_path: Path) -> None:
    original = deliver(tmp_path, "a.json", FIRST)
    ledger = ClaimLedger([original], [])
    before = ledger.claims[0]
    ledger.add_valid({**original, **CREDIT, "source_file": "b.json", "record_id": "changed"})
    assert len(ledger.claims[0]["payment_history"]) == 4
    assert len(before["payment_history"]) == len(original["payment_history"]) == 2


@pytest.mark.parametrize("field", ["source_file", "record_version", "internal_billing_id"])
def test_legacy_openings_require_original_metadata(tmp_path: Path, field: str) -> None:
    row = deliver(tmp_path, "a.json", FIRST)
    del row["payment_history"], row[field]
    source = tmp_path / "claims.json"
    data = {"etl_summary": {"target_schema_version": "3.2"}, "consolidated_billing_entries": [row]}
    source.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(BillingError, match="history"):
        read_consolidated(source)


@pytest.mark.parametrize("build", [build_patient_view, build_billing_summary])
def test_duplicate_claim_cannot_double_report_history(tmp_path: Path, build) -> None:
    deliver(tmp_path, "a.json", FIRST)
    path = tmp_path / "out" / CONSOLIDATED_NAME
    data = read(path)
    data["consolidated_billing_entries"] *= 2
    data["etl_summary"].update(total_transactions=4, total_records_loaded=2)
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(BillingError, match="Duplicate claim"):
        build(path, tmp_path / "report.json")
