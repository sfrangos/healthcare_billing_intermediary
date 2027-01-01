import json
import logging
from pathlib import Path

import pytest

from etl.claim_ledger import claim_key, internal_billing_id
from etl.diagnostics import BillingError, InputFileError
from etl.etl_merge_medical_billing import build_consolidated, default_input_files
from etl.paths import CONSOLIDATED_NAME, ERROR_NAME
from etl.pipeline import build_reports
from etl.recovery import check_recovery
from tests.helpers import read, sample_row, write_rmg_file

UPDATE = {"insurance_paid": 130.0, "remaining_balance": 45.0, "entry_id": "RMG-0050"}


class Folders:
    def __init__(self, root: Path) -> None:
        self.inputs = root / "in"
        self.outputs = root / "out"
        self.inputs.mkdir()

    def run(self, **options: object) -> None:
        build_consolidated(self.inputs, self.outputs, **options)

    def deliver(self, name: str, *entries: dict) -> None:
        """Write one input file and process it."""
        write_rmg_file(self.inputs / name, *entries)
        self.run()

    @property
    def payload(self) -> dict:
        return read(self.outputs / "medical_billing_consolidated.json")

    @property
    def claims(self) -> dict[str, dict]:
        return {row["claim_lifecycle_id"]: row for row in self.payload["consolidated_billing_entries"]}

    @property
    def stats(self) -> list[dict]:
        return self.payload["etl_summary"]["input_stats"]

    @property
    def rejected(self) -> list[dict]:
        return read(self.outputs / "medical_billing_erroneous.json")["erroneous_records"]

    def input_names(self) -> list[str]:
        return sorted(path.name for path in self.inputs.iterdir())

    def output_text(self) -> dict[str, str]:
        return {path.name: path.read_text(encoding="utf-8") for path in self.outputs.iterdir()}


@pytest.fixture
def folders(tmp_path: Path) -> Folders:
    return Folders(tmp_path)


CLAIM = sample_row()["claim_lifecycle_id"]


def test_input_files_skip_processed_and_other_types(tmp_path: Path) -> None:
    for name in ("d.json", "b.json.processed", "c.txt", "a.json"):
        (tmp_path / name).write_text("{}", encoding="utf-8")
    assert default_input_files(tmp_path) == ["a.json", "d.json"]


def test_claim_key_prefers_the_tracking_id() -> None:
    assert claim_key(sample_row()) == ("claim_lifecycle_id", CLAIM)
    svp = {**sample_row(), "claim_lifecycle_id": None, "claim_tracking_id": "TRK-1"}
    assert claim_key(svp) == ("claim_tracking_id", "TRK-1")


# Story 008: carry claims over between runs


def test_new_file_is_added_to_earlier_claims(folders: Folders) -> None:
    folders.deliver("a.json", {})
    folders.deliver("b.json", {"claim_lifecycle_id": "CLM-2"})
    assert list(folders.claims) == [CLAIM, "CLM-2"]
    assert folders.payload["etl_summary"]["claims_carried_over"] == 1


def test_new_file_updates_an_earlier_claim(folders: Folders) -> None:
    folders.deliver("a.json", {})
    folders.deliver("b.json", UPDATE)
    assert len(folders.claims) == 1
    assert folders.claims[CLAIM]["remaining_balance"] == 45.0


def test_rebuild_uses_only_the_files_in_the_run(folders: Folders) -> None:
    folders.deliver("a.json", {}, {"claim_lifecycle_id": "CLM-BAD", "patient_id": None})
    write_rmg_file(folders.inputs / "b.json", {"claim_lifecycle_id": "CLM-2"})
    folders.run(rebuild=True)
    assert list(folders.claims) == ["CLM-2"]
    assert folders.rejected == []


@pytest.mark.parametrize("content", ["{broken", "[]", '{"consolidated_billing_entries": null}', '{"consolidated_billing_entries": [1]}'])
def test_unreadable_earlier_results_stop_the_run(folders: Folders, content: str) -> None:
    folders.outputs.mkdir()
    (folders.outputs / "medical_billing_consolidated.json").write_text(content, encoding="utf-8")
    write_rmg_file(folders.inputs / "a.json", {})
    with pytest.raises(ValueError, match="medical_billing_consolidated.json.*--rebuild"):
        folders.run()
    assert folders.output_text() == {"medical_billing_consolidated.json": content}
    assert folders.input_names() == ["a.json"]


def test_rejected_records_stay_listed_until_corrected(folders: Folders) -> None:
    folders.deliver("a.json", {"patient_id": None})
    folders.deliver("b.json", {"claim_lifecycle_id": "CLM-2", "entry_id": "RMG-0002"})
    assert [entry["claim_lifecycle_id"] for entry in folders.rejected] == [CLAIM]
    folders.deliver("c.json", {"entry_id": "RMG-0003"})
    assert folders.rejected == []


def test_record_rejected_for_a_missing_claim_id_is_cleared_by_its_correction(folders: Folders) -> None:
    folders.deliver("a.json", {"claim_lifecycle_id": None})
    assert len(folders.rejected) == 1
    folders.deliver("b.json", {})
    assert folders.rejected == []


def test_same_bad_file_twice_is_listed_once(folders: Folders) -> None:
    bad = {"patient_id": None}, {"claim_lifecycle_id": ["not", "text"], "entry_id": "RMG-0002"}
    folders.deliver("a.json", *bad)
    folders.deliver("b.json", *bad)
    assert len(folders.rejected) == 2


# Story 009: one ID and a version for each claim


def test_update_keeps_the_id_and_raises_the_version(folders: Folders) -> None:
    folders.deliver("a.json", {})
    first = folders.claims[CLAIM]
    folders.deliver("b.json", UPDATE)
    second = folders.claims[CLAIM]
    assert first["record_id"] != second["record_id"]
    assert first["internal_billing_id"] == second["internal_billing_id"]
    assert (first["record_version"], second["record_version"]) == (1, 2)


def test_versions_count_within_one_run(folders: Folders) -> None:
    write_rmg_file(folders.inputs / "a.json", {})
    write_rmg_file(folders.inputs / "b.json", UPDATE)
    folders.run()
    assert folders.claims[CLAIM]["record_version"] == 2


def test_resending_the_same_claim_is_not_a_new_version(folders: Folders) -> None:
    folders.deliver("a.json", {})
    folders.deliver("b.json", {})
    assert folders.claims[CLAIM]["record_version"] == 1
    assert folders.stats[0]["unchanged_from_file"] == 1


def test_different_claims_have_different_ids() -> None:
    other = {**sample_row(), "claim_lifecycle_id": "CLM-2"}
    assert internal_billing_id(sample_row()) != internal_billing_id(other)


def test_carried_over_claims_get_current_ids(folders: Folders) -> None:
    folders.deliver("a.json", {})
    path = folders.outputs / "medical_billing_consolidated.json"
    payload = folders.payload
    payload["etl_summary"]["target_schema_version"] = "3.2"
    del payload["etl_summary"]["total_transactions"]
    del payload["consolidated_billing_entries"][0]["payment_history"]
    payload["consolidated_billing_entries"][0]["internal_billing_id"] = "mbid_from_an_older_release"
    del payload["consolidated_billing_entries"][0]["has_rejected_update"]
    path.write_text(json.dumps(payload), encoding="utf-8")
    folders.deliver("b.json", {"claim_lifecycle_id": "CLM-2"})
    assert folders.claims[CLAIM]["internal_billing_id"] == internal_billing_id(sample_row())
    assert folders.claims[CLAIM]["has_rejected_update"] is False


# Story 010: flag claims with a rejected update


def test_rejected_update_flags_the_claim_until_a_valid_one_arrives(folders: Folders) -> None:
    folders.deliver("a.json", {})
    assert folders.claims[CLAIM]["has_rejected_update"] is False
    folders.deliver("b.json", {**UPDATE, "remaining_balance": -1})
    assert folders.claims[CLAIM]["has_rejected_update"] is True
    assert folders.claims[CLAIM]["remaining_balance"] == 175.0
    assert folders.payload["etl_summary"]["claims_with_rejected_update"] == 1
    folders.deliver("c.json", {"claim_lifecycle_id": "CLM-2"})
    assert folders.claims[CLAIM]["has_rejected_update"] is True
    folders.deliver("d.json", UPDATE)
    assert folders.claims[CLAIM]["has_rejected_update"] is False
    assert folders.payload["etl_summary"]["claims_with_rejected_update"] == 0


def test_rejected_update_without_a_claim_id_is_matched_by_record_id(folders: Folders) -> None:
    folders.deliver("a.json", {})
    folders.deliver("b.json", {"claim_lifecycle_id": None})
    assert folders.claims[CLAIM]["has_rejected_update"] is True


def test_reused_record_id_does_not_mix_up_different_claims(folders: Folders) -> None:
    folders.deliver("a.json", {"claim_lifecycle_id": "CLM-1", "patient_id": None})
    folders.deliver("b.json", {"claim_lifecycle_id": "CLM-2"})
    folders.deliver("c.json", {"claim_lifecycle_id": "CLM-3", "patient_id": None})
    assert [entry["claim_lifecycle_id"] for entry in folders.rejected] == ["CLM-1", "CLM-3"]
    assert folders.claims["CLM-2"]["has_rejected_update"] is False


def test_unreadable_claim_id_is_matched_by_record_id(folders: Folders) -> None:
    folders.deliver("a.json", {"claim_lifecycle_id": ["not", "text"]})
    folders.deliver("b.json", {})
    assert folders.rejected == []


def test_rejected_record_followed_by_a_valid_one_in_the_same_file(folders: Folders) -> None:
    folders.deliver("a.json", {"patient_id": None}, {})
    assert folders.claims[CLAIM]["has_rejected_update"] is False
    assert folders.rejected == []


# Failures must not lose claims


@pytest.mark.parametrize("content", ["{not json", '{"unknown_schema": []}'])
def test_bad_input_file_changes_nothing_and_rerun_recovers(folders: Folders, content: str) -> None:
    folders.deliver("a.json", {})
    before = folders.output_text()
    write_rmg_file(folders.inputs / "b.json", {"claim_lifecycle_id": "CLM-2"})
    (folders.inputs / "c_bad.json").write_text(content, encoding="utf-8")

    with pytest.raises(ValueError, match="c_bad.json"):
        folders.run()
    assert folders.output_text() == before
    assert folders.input_names() == ["a.json.processed", "b.json", "c_bad.json"]

    (folders.inputs / "c_bad.json").unlink()
    folders.run()
    assert list(folders.claims) == [CLAIM, "CLM-2"]


def test_failed_write_keeps_earlier_results_and_inputs(folders: Folders, monkeypatch: pytest.MonkeyPatch) -> None:
    folders.deliver("a.json", {})
    before = folders.output_text()
    write_rmg_file(folders.inputs / "b.json", {"claim_lifecycle_id": "CLM-2"})

    def fail(self: Path, target: Path) -> Path:
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        folders.run()
    assert folders.output_text() == before
    assert folders.input_names() == ["a.json.processed", "b.json"]


def test_failed_rename_leaves_every_input_unprocessed(folders: Folders, monkeypatch: pytest.MonkeyPatch) -> None:
    write_rmg_file(folders.inputs / "a.json", {})
    write_rmg_file(folders.inputs / "b_locked.json", {"claim_lifecycle_id": "CLM-2"})
    real_replace = Path.replace

    def replace_unless_locked(self: Path, target: Path) -> Path:
        if self.name == "b_locked.json":
            raise PermissionError("file is open in another program")
        return real_replace(self, target)

    monkeypatch.setattr(Path, "replace", replace_unless_locked)
    with pytest.raises(PermissionError):
        folders.run()
    assert folders.input_names() == ["a.json", "b_locked.json"]


def test_reused_file_name_keeps_the_archived_input(folders: Folders) -> None:
    folders.deliver("claims.json", {})
    folders.deliver("claims.json", {"claim_lifecycle_id": "CLM-2"})
    assert folders.input_names() == ["claims.json.1.processed", "claims.json.processed"]
    assert folders.stats[0]["processed_file"] == "claims.json.1.processed"
    folders.deliver("claims.json", {})
    assert len(folders.input_names()) == 2


# Options and output


def test_stats_count_new_replaced_and_unchanged_claims(folders: Folders) -> None:
    folders.deliver("a.json", {}, {"claim_lifecycle_id": "CLM-2"})
    folders.deliver("b.json", UPDATE, {"claim_lifecycle_id": "CLM-2"}, {"claim_lifecycle_id": "CLM-3"})
    stats = folders.stats[0]
    assert [stats[f"{kind}_from_file"] for kind in ("new", "replaced", "unchanged")] == [1, 1, 1]
    assert folders.payload["etl_summary"]["replacements_applied"] == 1


def test_dry_run_changes_nothing(folders: Folders) -> None:
    write_rmg_file(folders.inputs / "a.json", {})
    folders.run(dry_run=True)
    assert folders.input_names() == ["a.json"]
    assert not folders.outputs.exists()


def test_keep_input_leaves_files_in_place(folders: Folders) -> None:
    write_rmg_file(folders.inputs / "a.json", {})
    folders.run(keep_input=True)
    assert folders.input_names() == ["a.json"]
    assert folders.stats[0]["processed_file"] is None


def test_only_the_named_files_are_read(folders: Folders) -> None:
    write_rmg_file(folders.inputs / "a.json", {})
    write_rmg_file(folders.inputs / "b.json", {"claim_lifecycle_id": "CLM-2"})
    folders.run(input_files=["b.json"])
    assert list(folders.claims) == ["CLM-2"]
    assert folders.input_names() == ["a.json", "b.json.processed"]


def test_empty_file_list_does_not_process_the_folder(folders: Folders) -> None:
    write_rmg_file(folders.inputs / "a.json", {})
    with pytest.raises(ValueError, match="No JSON input files"):
        folders.run(input_files=[])
    assert folders.input_names() == ["a.json"]


def test_input_and_output_must_be_different_folders(tmp_path: Path) -> None:
    write_rmg_file(tmp_path / "a.json", {})
    with pytest.raises(ValueError, match="different folders"):
        build_consolidated(tmp_path, tmp_path)
    assert [path.name for path in tmp_path.iterdir()] == ["a.json"]


def test_error_file_is_strict_json_when_input_has_nan(folders: Folders) -> None:
    folders.deliver("a.json", {"charge_amount": float("nan")})

    def reject(constant: str) -> None:
        pytest.fail(f"not valid JSON: {constant}")

    text = (folders.outputs / "medical_billing_erroneous.json").read_text(encoding="utf-8")
    assert json.loads(text, parse_constant=reject)["total_erroneous_records"] == 1


def test_output_and_log_hold_no_paths_or_patient_details(folders: Folders, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG):
        folders.deliver("a.json", {}, {"claim_lifecycle_id": "CLM-2", "date_of_birth": "bad"})
    row = sample_row()
    for field in ("patient_name", "patient_id", "date_of_birth", "icd10_code"):
        assert row[field] not in caplog.text
    assert not [name for name, text in folders.output_text().items() if folders.inputs.parent.name in text]


@pytest.mark.parametrize("name", ["medical_billing_consolidated.json", "medical_billing_erroneous.json"])
def test_missing_ledger_file_stops_incremental_run(folders: Folders, name: str) -> None:
    folders.deliver("a.json", {}, {"claim_lifecycle_id": "bad", "patient_id": None})
    (folders.outputs / name).unlink()
    before = folders.output_text()
    write_rmg_file(folders.inputs / "b.json", UPDATE)
    with pytest.raises(ValueError, match="--rebuild"):
        folders.run()
    assert folders.output_text() == before
    assert "b.json" in folders.input_names()
    folders.run(rebuild=True)
    assert folders.claims[CLAIM]["record_version"] == 1


@pytest.mark.parametrize("damage", ["different run", "duplicate claim", "invalid version", "missing reasons", "truncated claims"])
def test_damaged_ledger_is_not_overwritten(folders: Folders, damage: str) -> None:
    folders.deliver("a.json", {}, {"claim_lifecycle_id": "bad", "patient_id": None})
    path = folders.outputs / "medical_billing_consolidated.json"
    payload = folders.payload
    if damage == "different run":
        payload["generated_at_utc"] = "different"
    elif damage == "duplicate claim":
        payload["consolidated_billing_entries"] *= 2
        payload["etl_summary"]["total_records_loaded"] = 2
    elif damage == "truncated claims":
        payload["consolidated_billing_entries"].clear()
    elif damage == "invalid version":
        payload["consolidated_billing_entries"][0]["record_version"] = "one"
    else:
        path = folders.outputs / "medical_billing_erroneous.json"
        payload = read(path)
        del payload["erroneous_records"][0]["errors"]
    path.write_text(json.dumps(payload), encoding="utf-8")
    before = folders.output_text()
    with pytest.raises(ValueError, match="--rebuild"):
        folders.deliver("b.json", UPDATE)
    assert folders.output_text() == before


@pytest.mark.parametrize("stamp", ["missing", None, True, "private-value", "2026-01-01T12:00:00"])
def test_ledger_pair_requires_a_batch_timestamp(folders: Folders, stamp: object) -> None:
    folders.deliver("a.json", {})
    for name in (CONSOLIDATED_NAME, ERROR_NAME):
        path = folders.outputs / name
        payload = read(path)
        if stamp == "missing":
            del payload["generated_at_utc"]
            if name == CONSOLIDATED_NAME:
                del payload["etl_summary"]
                payload["consolidated_billing_entries"].clear()
        else:
            payload["generated_at_utc"] = stamp
        path.write_text(json.dumps(payload), encoding="utf-8")
    before = folders.output_text()
    with pytest.raises(ValueError, match="--rebuild") as exc:
        folders.deliver("b.json", {"claim_lifecycle_id": "other"})
    assert "private-value" not in str(exc.value)
    assert folders.output_text() == before
    assert "b.json" in folders.input_names()


@pytest.mark.parametrize(("name", "field"), [
    (CONSOLIDATED_NAME, "total_records_loaded"), (ERROR_NAME, "total_erroneous_records"),
])
@pytest.mark.parametrize("count", [True, 1.0, 0, None, "missing"])
def test_invalid_batch_counts_stop_import(folders: Folders, name: str, field: str, count: object) -> None:
    folders.deliver("a.json", {}, {"claim_lifecycle_id": "bad", "patient_id": None})
    path = folders.outputs / name
    payload = read(path)
    metadata = payload["etl_summary"] if name == CONSOLIDATED_NAME else payload
    if count == "missing":
        del metadata[field]
    else:
        metadata[field] = count
    path.write_text(json.dumps(payload), encoding="utf-8")
    before = folders.output_text()
    with pytest.raises(ValueError, match="record count"):
        folders.deliver("b.json", UPDATE)
    assert folders.output_text() == before
    assert "b.json" in folders.input_names()


def test_missing_record_id_cannot_clear_an_unidentified_rejection(folders: Folders) -> None:
    folders.deliver("a.json", {"entry_id": None, "claim_lifecycle_id": None})
    folders.deliver("b.json", {"entry_id": None})
    assert len(folders.rejected) == 1
    assert not folders.claims[CLAIM]["has_rejected_update"]


def test_new_record_id_clears_a_rejection_matched_to_the_same_claim(folders: Folders) -> None:
    folders.deliver("a.json", {})
    folders.deliver("b.json", {"claim_lifecycle_id": None})
    folders.deliver("c.json", UPDATE)
    assert folders.rejected == []
    assert not folders.claims[CLAIM]["has_rejected_update"]


def test_ambiguous_record_id_does_not_guess_which_claim_changed(folders: Folders) -> None:
    folders.deliver("a.json", {}, {"claim_lifecycle_id": "other"})
    folders.deliver("b.json", {"claim_lifecycle_id": None})
    assert not any(row["has_rejected_update"] for row in folders.claims.values())
    folders.deliver("c.json", {})
    assert len(folders.rejected) == 1


def test_reused_record_id_does_not_clear_another_claims_rejection(folders: Folders) -> None:
    folders.deliver("a.json", {})
    folders.deliver("b.json", {"claim_lifecycle_id": None})
    folders.deliver("c.json", {"claim_lifecycle_id": "other"})
    assert len(folders.rejected) == 1
    assert folders.claims[CLAIM]["has_rejected_update"]
    folders.deliver("d.json", UPDATE)
    assert folders.rejected == []


def test_numeric_format_does_not_change_version(folders: Folders) -> None:
    folders.deliver("a.json", {})
    folders.deliver("b.json", {"charge_amount": 175})
    assert folders.stats[0]["unchanged_from_file"] == 1
    assert folders.claims[CLAIM]["record_version"] == 1


def test_numeric_zero_is_a_tracking_id(folders: Folders) -> None:
    folders.deliver("a.json", {"claim_lifecycle_id": 0, "patient_id": 0})
    folders.deliver("b.json", {**UPDATE, "claim_lifecycle_id": 0, "patient_id": 0})
    assert folders.claims[0]["record_version"] == 2
    assert folders.rejected == []


def test_overflowing_number_is_preserved_as_text_in_rejection(folders: Folders) -> None:
    path = folders.inputs / "input.json"
    write_rmg_file(path, {"charge_amount": "overflow"})
    path.write_text(path.read_text(encoding="utf-8").replace('"overflow"', "1e999"), encoding="utf-8")
    folders.run()
    assert folders.rejected[0]["record"]["charge_amount"] == "1e999"
    assert "Infinity" not in folders.output_text()["medical_billing_erroneous.json"]


def test_database_row_coerces_numeric_text_fields() -> None:
    from db.load_claims import _database_row

    row = {
        **sample_row(),
        "internal_billing_id": "mbid_test",
        "provider_id": 123456,
        "provider_name": 99,
        "insurance_provider": 7,
        "department": 42,
        "service_description": 100,
    }
    db_row = _database_row(row)
    assert db_row["provider_id"] == "123456"
    assert db_row["provider_name"] == "99"
    assert db_row["insurance_provider"] == "7"
    assert db_row["department"] == "42"
    assert db_row["service_description"] == "100"


def write_other_provider(folders: Folders, name: str, **entry: object) -> None:
    write_rmg_file(folders.inputs / name, entry)
    payload = read(folders.inputs / name)
    payload["provider"] = {"provider_id": "NPI-2", "name": "Lakeside"}
    (folders.inputs / name).write_text(json.dumps(payload), encoding="utf-8")


def rejections(folders: Folders) -> list[dict]:
    return read(folders.outputs / ERROR_NAME)["erroneous_records"]


def test_claim_id_reused_by_another_provider_does_not_replace_the_claim(folders: Folders) -> None:
    folders.deliver("a.json", {"claim_lifecycle_id": "CLM-0001"})
    before = folders.claims["CLM-0001"]
    write_other_provider(folders, "b.json", claim_lifecycle_id="CLM-0001", patient_id="PT-2", entry_id="R-2")
    folders.run()
    assert folders.claims["CLM-0001"] == before
    [entry] = rejections(folders)
    assert entry["errors"] == ["Claim ID is already used by another provider."]

    # The first provider's next update must not discard the second provider's record.
    folders.deliver("c.json", {**UPDATE, "claim_lifecycle_id": "CLM-0001"})
    assert folders.claims["CLM-0001"]["record_version"] == 2
    assert rejections(folders) == [entry]

    write_other_provider(folders, "d.json", claim_lifecycle_id="CLM-0002", patient_id="PT-2", entry_id="R-2")
    folders.run()
    assert set(folders.claims) == {"CLM-0001", "CLM-0002"}
    assert rejections(folders) == []


def test_invalid_record_from_another_provider_does_not_flag_the_claim(folders: Folders) -> None:
    folders.deliver("a.json", {})
    write_other_provider(folders, "b.json", cpt_code="bad", entry_id="R-2")
    folders.run()
    [claim] = folders.claims.values()
    assert not claim["has_rejected_update"]
    assert len(rejections(folders)[0]["errors"]) == 2


@pytest.mark.parametrize("field", ["claim_lifecycle_id", "entry_id", "patient_name"])
def test_broken_unicode_rejects_only_its_record(folders: Folders, field: str) -> None:
    folders.deliver("a.json", {"claim_lifecycle_id": "good"}, {"claim_lifecycle_id": "bad", field: "x\ud800"})
    assert set(folders.claims) == {"good"}
    assert len(rejections(folders)) == 1


def test_broken_unicode_file_name_is_refused(folders: Folders) -> None:
    with pytest.raises(BillingError, match="valid Unicode"):
        folders.run(input_files=["\ud800.json"])


@pytest.mark.parametrize("depth", [60, 900, 5000])
def test_excessive_nesting_names_the_file_and_changes_nothing(folders: Folders, depth: int) -> None:
    source = folders.inputs / "deep.json"
    write_rmg_file(source, {"patient_name": "@"})
    source.write_text(source.read_text(encoding="utf-8").replace('"@"', "[" * depth + "]" * depth), encoding="utf-8")
    with pytest.raises(InputFileError, match="deep.json"):
        folders.run()
    assert source.exists() and not (folders.outputs / CONSOLIDATED_NAME).exists()


def recovery_passes(folders: Folders) -> bool:
    build_reports(folders.outputs)
    return check_recovery(folders.inputs, folders.outputs) == 0


def test_resending_an_existing_claim_keeps_a_collision_listed(folders: Folders) -> None:
    folders.deliver("a.json", {"claim_lifecycle_id": "CLM-1"})
    write_other_provider(folders, "b.json", claim_lifecycle_id="CLM-9", entry_id="R-2")
    folders.run()
    write_other_provider(folders, "c.json", claim_lifecycle_id="CLM-1", entry_id="R-2")
    folders.run()
    write_other_provider(folders, "d.json", claim_lifecycle_id="CLM-9", entry_id="R-2")
    folders.run()
    assert len(rejections(folders)) == 1
    assert recovery_passes(folders)


def test_another_providers_claim_does_not_clear_an_earlier_rejection(folders: Folders) -> None:
    write_other_provider(folders, "a.json", cpt_code="bad", entry_id="R-2")
    folders.run()
    folders.deliver("b.json", {})
    assert len(rejections(folders)) == 1
    assert recovery_passes(folders)
    folders.deliver("c.json", UPDATE)
    assert len(rejections(folders)) == 1
    assert not next(iter(folders.claims.values()))["has_rejected_update"]
    assert recovery_passes(folders)


def test_invalid_number_as_claim_id_keeps_one_identity(folders: Folders) -> None:
    source = folders.inputs / "a.json"
    write_rmg_file(source, {"claim_lifecycle_id": "@"})
    source.write_text(source.read_text(encoding="utf-8").replace('"@"', "1e999"), encoding="utf-8")
    folders.run()
    assert recovery_passes(folders)

    # A ledger saved with the earlier, different ID is repaired by the next import.
    path = folders.outputs / ERROR_NAME
    data = read(path)
    data["erroneous_records"][0]["record"]["internal_billing_id"] = "mbid_old"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert not recovery_passes(folders)
    folders.deliver("b.json", {"claim_lifecycle_id": "other", "entry_id": "R-9"})
    assert recovery_passes(folders)


@pytest.mark.parametrize("field", ["provider_type", "provider_address", "provider_phone"])
def test_saved_structured_provider_details_still_open(folders: Folders, field: str) -> None:
    folders.deliver("a.json", {})
    path = folders.outputs / CONSOLIDATED_NAME
    data = read(path)
    data["consolidated_billing_entries"][0][field] = {"value": "saved earlier"}
    path.write_text(json.dumps(data), encoding="utf-8")
    folders.deliver("b.json", {"claim_lifecycle_id": "other"})
    assert len(folders.claims) == 2


@pytest.mark.parametrize("value", [{"name": "x"}, ["x"], True])
def test_database_row_refuses_structured_text(value: object) -> None:
    from db.load_claims import _database_row

    with pytest.raises(BillingError):
        _database_row({**sample_row(), "internal_billing_id": "mbid_1", "provider_name": value})
