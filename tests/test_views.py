import json
from pathlib import Path

import pytest

from etl.build_billing_summary import build_billing_summary
from etl.build_patient_claims_view import build_patient_view
from tests.helpers import read, sample_row


def write_claims(folder: Path, *changes: dict) -> Path:
    path = folder / "consolidated.json"
    rows = [{**sample_row(), **change} for change in changes]
    path.write_text(json.dumps({"consolidated_billing_entries": rows}), encoding="utf-8")
    return path


def patient_view(folder: Path, *changes: dict) -> dict:
    return read(build_patient_view(write_claims(folder, *changes), folder / "new" / "view.json"))


def summary(folder: Path, *changes: dict) -> dict:
    return read(build_billing_summary(write_claims(folder, *changes), folder / "new" / "summary.json"))


PAID = {"insurance_paid": 100.1, "patient_paid": 20.2, "remaining_balance": 54.7}


def test_patient_view_shows_balances_and_totals(tmp_path: Path) -> None:
    patient = patient_view(tmp_path, {}, PAID)["patients"][0]
    claim = patient["claims"][1]
    assert (claim["insurance_due"], claim["patient_paid"], claim["remaining_balance"]) in [(130.0, 20.2, 54.7), (130.0, 0.0, 175.0)]
    assert (patient["total_charged"], patient["total_paid"], patient["total_remaining"]) == (350.0, 120.3, 229.7)


def test_patient_view_shows_tracking_id_and_rejected_update(tmp_path: Path) -> None:
    claim = patient_view(tmp_path, {"claim_tracking_id": "TRK-1", "has_rejected_update": True})["patients"][0]["claims"][0]
    assert claim["claim_tracking_id"] == "TRK-1"
    assert claim["has_rejected_update"] is True


@pytest.mark.parametrize("field", ["patient_id", "record_id"])
def test_patient_view_sorts_mixed_id_types(tmp_path: Path, field: str) -> None:
    assert patient_view(tmp_path, {}, {field: 7})["total_claims"] == 2


def test_view_survives_missing_consolidated_file(tmp_path: Path) -> None:
    view = tmp_path / "view.json"
    view.write_text("previous run", encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        build_patient_view(tmp_path / "missing.json", view)
    assert view.read_text(encoding="utf-8") == "previous run"


def test_summary_groups_by_payer_and_provider(tmp_path: Path) -> None:
    result = summary(
        tmp_path,
        {"insurance_provider": "Aetna", "provider_id": "P1", "provider_name": "One"},
        {"insurance_provider": "Aetna", "provider_id": "P2", "provider_name": "Two", **PAID},
        {"insurance_provider": "Cigna", "provider_id": "P2", "provider_name": "Two", **PAID},
    )
    assert result["by_payer"] == [
        {"insurance_provider": "Aetna", "claims": 2, "charged": 350.0,
         "adjustments": 0.0, "write_offs": 0.0, "net_charged": 350.0, "paid": 120.3,
         "refunded": 0, "net_paid": 120.3, "credits": 0, "remaining": 229.7},
        {"insurance_provider": "Cigna", "claims": 1, "charged": 175.0,
         "adjustments": 0.0, "write_offs": 0.0, "net_charged": 175.0, "paid": 120.3,
         "refunded": 0, "net_paid": 120.3, "credits": 0, "remaining": 54.7},
    ]
    assert [(p["provider_id"], p["provider_name"], p["remaining"]) for p in result["by_provider"]] == [
        ("P1", "One", 175.0),
        ("P2", "Two", 109.4),
    ]
    assert result["totals"] == {
        "claims": 3, "charged": 525.0, "adjustments": 0.0, "write_offs": 0.0,
        "net_charged": 525.0, "paid": 240.6, "refunded": 0, "net_paid": 240.6, "credits": 0, "remaining": 284.4,
    }


def test_summary_totals_are_exact_to_the_cent(tmp_path: Path) -> None:
    small = {"charge_amount": 0.1, "insurance_due": 0.1, "patient_responsibility": 0, "remaining_balance": 0.1}
    assert summary(tmp_path, *[small] * 1003)["totals"]["remaining"] == 100.3


def test_summary_handles_a_missing_payer(tmp_path: Path) -> None:
    result = summary(tmp_path, {"insurance_provider": None}, {"insurance_provider": "Aetna"})
    assert {group["insurance_provider"] for group in result["by_payer"]} == {None, "Aetna"}


def test_summary_distinguishes_providers_without_ids(tmp_path: Path) -> None:
    result = summary(
        tmp_path,
        {"provider_id": None, "provider_name": "One"},
        {"provider_id": None, "provider_name": "Two"},
        {"provider_id": None, "provider_name": "One"},
    )
    assert [(p["provider_name"], p["claims"]) for p in result["by_provider"]] == [("One", 2), ("Two", 1)]
