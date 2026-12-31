import json
from pathlib import Path

import pytest

import etl.etl_merge_medical_billing as etl_merge
from etl.billing_normalizers import DEFAULT_NORMALIZER_REGISTRY
from etl.billing_validators import DEFAULT_RECORD_VALIDATOR
from etl.build_patient_claims_view import build_patient_view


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


def _write_rmg_file(path: Path, *entries: dict) -> None:
    rows = [{**_sample_valid_row(), "entry_id": "RMG-0001", **entry} for entry in entries]
    payload = {"provider": {"provider_id": "NPI-1376592048"}, "billing_entries": rows}
    path.write_text(json.dumps(payload), encoding="utf-8")


def _build_view(folder: Path, *rows: dict) -> dict:
    source = folder / "consolidated.json"
    source.write_text(json.dumps({"consolidated_billing_entries": rows}), encoding="utf-8")
    return json.loads(build_patient_view(source, folder / "view.json").read_text(encoding="utf-8"))


def test_failed_rename_leaves_every_input_unprocessed(
    billing_folders: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    inputs, _ = billing_folders
    _write_rmg_file(inputs / "b_locked.json", {"claim_lifecycle_id": "CLM-2"})
    real_replace = Path.replace

    def replace_unless_locked(self: Path, target: Path) -> Path:
        if self.name == "b_locked.json":
            raise PermissionError("file is open in another program")
        return real_replace(self, target)

    monkeypatch.setattr(Path, "replace", replace_unless_locked)
    with pytest.raises(PermissionError):
        etl_merge.build_fresh_consolidated()

    assert sorted(p.name for p in inputs.iterdir()) == ["a_good.json", "b_locked.json"]


def test_reused_file_name_keeps_the_archived_input(billing_folders: tuple[Path, Path]) -> None:
    inputs, _ = billing_folders
    archived = inputs / "a_good.json.processed"
    archived.write_text("january", encoding="utf-8")

    payload = json.loads(etl_merge.build_fresh_consolidated().read_text(encoding="utf-8"))

    assert archived.read_text(encoding="utf-8") == "january"
    assert (inputs / "a_good.json.1.processed").exists()
    assert payload["etl_summary"]["input_stats"][0]["processed_file"] == "a_good.json.1.processed"


def test_reprocessing_the_same_file_does_not_add_copies(billing_folders: tuple[Path, Path]) -> None:
    inputs, _ = billing_folders
    (inputs / "a_good.json.processed").write_bytes((inputs / "a_good.json").read_bytes())
    etl_merge.build_fresh_consolidated()
    assert [p.name for p in inputs.iterdir()] == ["a_good.json.processed"]


def test_outputs_do_not_contain_local_paths(billing_folders: tuple[Path, Path]) -> None:
    _, outputs = billing_folders
    view = build_patient_view(etl_merge.build_fresh_consolidated(), outputs / "view.json")

    errors = json.loads((outputs / "erroneous.json").read_text(encoding="utf-8"))
    assert errors["source_folder"] == "in"
    assert json.loads(view.read_text(encoding="utf-8"))["source_file"] == "consolidated.json"


def test_patient_view_includes_svp_tracking_id(tmp_path: Path) -> None:
    claim = {**_sample_valid_row(), "claim_lifecycle_id": None, "claim_tracking_id": "TRK-1"}
    view = _build_view(tmp_path, claim)
    assert view["patients"][0]["claims"][0]["claim_tracking_id"] == "TRK-1"


@pytest.mark.parametrize("field", ["patient_id", "record_id"])
def test_patient_view_sorts_mixed_id_types(tmp_path: Path, field: str) -> None:
    view = _build_view(tmp_path, _sample_valid_row(), {**_sample_valid_row(), field: 7})
    assert view["total_claims"] == 2


@pytest.mark.parametrize(
    "content",
    [
        b'{"billing_entries": [{"patient_name": "Jos\xe9"}]}',
        b"5",
        b"[]",
        b'{"billing_entries": null}',
        b'{"provider": null, "billing_entries": [{}]}',
        b'{"billing_entries": [1]}',
    ],
    ids=["wrong encoding", "number", "list", "null entries", "null provider", "non-object entry"],
)
def test_unreadable_input_error_names_the_file(tmp_path: Path, content: bytes) -> None:
    source = tmp_path / "broken.json"
    source.write_bytes(content)
    with pytest.raises(ValueError, match="broken.json"):
        DEFAULT_NORMALIZER_REGISTRY.normalize_file_rows(source, load_order=1)


def test_input_with_byte_order_mark_is_read(tmp_path: Path) -> None:
    source = tmp_path / "bom.json"
    source.write_text('{"billing_entries": [{"entry_id": "RMG-1"}]}', encoding="utf-8-sig")
    rows = DEFAULT_NORMALIZER_REGISTRY.normalize_file_rows(source, load_order=1)
    assert rows[0]["record_id"] == "RMG-1"


def test_claims_without_record_id_get_distinct_internal_ids() -> None:
    first = {**_sample_valid_row(), "record_id": None, "claim_lifecycle_id": "CLM-1"}
    second = {**first, "claim_lifecycle_id": "CLM-2"}
    assert etl_merge._compute_internal_billing_id(first) != etl_merge._compute_internal_billing_id(second)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("service_date", "2026-1-3"),
        ("claim_lifecycle_id", ["CLM-1"]),
        ("patient_id", {"id": 1}),
        ("patient_name", ["James"]),
        ("charge_amount", 10**400),
    ],
)
def test_validator_rejects_malformed_value(field: str, value: object) -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate({**_sample_valid_row(), field: value})
    assert any(field in err for err in errors), errors


def test_stats_count_new_and_replaced_claims_separately(billing_folders: tuple[Path, Path]) -> None:
    inputs, _ = billing_folders
    _write_rmg_file(inputs / "b_update.json", {}, {"claim_lifecycle_id": "CLM-NEW"})

    payload = json.loads(etl_merge.build_fresh_consolidated().read_text(encoding="utf-8"))
    stats = payload["etl_summary"]["input_stats"]
    assert [(s["new_from_file"], s["replaced_from_file"]) for s in stats] == [(1, 0), (1, 1)]


def test_error_file_is_strict_json_when_input_has_nan(billing_folders: tuple[Path, Path]) -> None:
    inputs, outputs = billing_folders
    _write_rmg_file(inputs / "b_nan.json", {"charge_amount": float("nan")})
    etl_merge.build_fresh_consolidated()

    def reject(constant: str) -> None:
        pytest.fail(f"not valid JSON: {constant}")

    text = (outputs / "erroneous.json").read_text(encoding="utf-8")
    assert json.loads(text, parse_constant=reject)["total_erroneous_records"] == 1


def test_empty_file_list_does_not_process_the_folder(billing_folders: tuple[Path, Path]) -> None:
    inputs, _ = billing_folders
    with pytest.raises(ValueError, match="No JSON input files"):
        etl_merge.build_fresh_consolidated(input_files=[])
    assert [p.name for p in inputs.iterdir()] == ["a_good.json"]


def test_custom_output_folders_are_created(billing_folders: tuple[Path, Path], tmp_path: Path) -> None:
    new = tmp_path / "new"
    consolidated = etl_merge.build_fresh_consolidated(
        output_path=new / "a" / "c.json", error_output_path=new / "b" / "e.json"
    )
    assert build_patient_view(consolidated, new / "c" / "v.json").exists()
    assert (new / "b" / "e.json").exists()
