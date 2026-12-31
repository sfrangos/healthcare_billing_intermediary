import json
from pathlib import Path

import pytest

import etl.etl_merge_medical_billing as etl_merge
from etl.build_patient_claims_view import build_patient_view
from etl.billing_validators import DEFAULT_RECORD_VALIDATOR


def _sample_valid_row() -> dict:
    return {
        "source_schema": "schema_rmg",
        "provider_id": "NPI-1376592048",
        "record_id": "RMG-0001",
        "claim_lifecycle_id": "CLM-LIFE-NPI-1376592048-RMG-0001",
        "claim_tracking_id": None,
        "patient_id": "PT-1001",
        "patient_name": "James Carter",
        "date_of_birth": "1984-03-12",
        "service_date": "2026-04-01",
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


def test_validator_accepts_valid_row() -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate(_sample_valid_row())
    assert errors == [], f"Expected no errors, got: {errors}"


def test_validator_rejects_missing_id_and_bad_date() -> None:
    row = _sample_valid_row()
    row["patient_id"] = None
    row["date_of_birth"] = "04/31/1989"
    errors = DEFAULT_RECORD_VALIDATOR.validate(row)
    assert any("patient identifier" in err for err in errors), errors
    assert any("date_of_birth" in err for err in errors), errors


def test_validator_rejects_numeric_type_mismatch() -> None:
    row = _sample_valid_row()
    row["charge_amount"] = "not-a-number"
    errors = DEFAULT_RECORD_VALIDATOR.validate(row)
    assert any("charge_amount" in err for err in errors), errors


def test_default_input_files_skips_processed(tmp_path: Path) -> None:
    for name in ("a.json", "b.json.processed", "c.txt", "d.json"):
        (tmp_path / name).write_text("{}", encoding="utf-8")

    files = etl_merge._default_input_files(input_folder=tmp_path)
    assert files == ["a.json", "d.json"], files


def test_lifecycle_dedupe_key_prefers_lifecycle_id() -> None:
    row = _sample_valid_row()
    key = etl_merge._lifecycle_dedupe_key(row)
    assert key == ("claim_lifecycle_id", "CLM-LIFE-NPI-1376592048-RMG-0001"), key


@pytest.fixture
def billing_folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """Point the ETL at temporary folders holding one good file and older output."""
    inputs = tmp_path / "in"
    outputs = tmp_path / "out"
    inputs.mkdir()
    outputs.mkdir()
    monkeypatch.setattr(etl_merge, "INPUT_FOLDER", inputs)
    monkeypatch.setattr(etl_merge, "OUTPUT_FOLDER", outputs)
    monkeypatch.setattr(etl_merge, "CONSOLIDATED_FILE", outputs / "consolidated.json")
    monkeypatch.setattr(etl_merge, "ERROR_FILE", outputs / "erroneous.json")

    entry = {**_sample_valid_row(), "entry_id": "RMG-0001"}
    good_file = {"provider": {"provider_id": "NPI-1376592048"}, "billing_entries": [entry]}
    (inputs / "a_good.json").write_text(json.dumps(good_file), encoding="utf-8")
    (outputs / "consolidated.json").write_text("previous run", encoding="utf-8")
    (outputs / "erroneous.json").write_text("previous run", encoding="utf-8")
    return inputs, outputs


@pytest.mark.parametrize("bad_content", ["{not json", '{"unknown_schema": []}'])
def test_bad_input_file_changes_nothing_and_rerun_recovers(
    billing_folders: tuple[Path, Path], bad_content: str
) -> None:
    inputs, outputs = billing_folders
    bad_file = inputs / "b_bad.json"
    bad_file.write_text(bad_content, encoding="utf-8")

    with pytest.raises(ValueError, match="b_bad.json"):
        etl_merge.build_fresh_consolidated()

    assert sorted(p.name for p in inputs.iterdir()) == ["a_good.json", "b_bad.json"]
    assert {p.name: p.read_text(encoding="utf-8") for p in outputs.iterdir()} == {
        "consolidated.json": "previous run",
        "erroneous.json": "previous run",
    }

    bad_file.unlink()
    payload = json.loads(etl_merge.build_fresh_consolidated().read_text(encoding="utf-8"))
    assert [row["record_id"] for row in payload["consolidated_billing_entries"]] == ["RMG-0001"]
    assert [p.name for p in inputs.iterdir()] == ["a_good.json.processed"]


def test_inputs_stay_unprocessed_when_output_cannot_be_written(
    billing_folders: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    inputs, _ = billing_folders

    def fail_to_write(*args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(etl_merge, "_write_json", fail_to_write)
    with pytest.raises(OSError, match="disk full"):
        etl_merge.build_fresh_consolidated()

    assert [p.name for p in inputs.iterdir()] == ["a_good.json"]


def test_patient_view_survives_missing_consolidated_file(tmp_path: Path) -> None:
    view = tmp_path / "view.json"
    view.write_text("previous run", encoding="utf-8")

    with pytest.raises(FileNotFoundError):
        build_patient_view(consolidated_path=tmp_path / "missing.json", output_path=view)

    assert view.read_text(encoding="utf-8") == "previous run"
