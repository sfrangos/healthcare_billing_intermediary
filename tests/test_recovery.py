import json
import os
from pathlib import Path

import pytest

import main
from etl import paths, recovery
from etl.paths import CONSOLIDATED_NAME, ERROR_NAME, PATIENT_VIEW_NAME, SUMMARY_NAME
from tests.helpers import read, write_rmg_file


def check(root: Path) -> int:
    return main.main(["--check-recovery", "--input", str(root / "in"), "--output", str(root / "out")])


@pytest.fixture
def batch(tmp_path: Path) -> Path:
    inputs = tmp_path / "in"
    inputs.mkdir()
    write_rmg_file(inputs / "private-patient.json", {}, {"patient_id": None})
    main.run_pipeline(inputs, tmp_path / "out")
    return tmp_path


def contents(root: Path) -> dict[Path, tuple[int, bytes | None]]:
    return {p: (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None) for p in root.rglob("*")}


def test_intact_batch_and_new_inputs_are_untouched(
    batch: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    (batch / "in" / "pending.json").write_bytes(b"{broken")
    before = contents(batch)
    assert check(batch) == 0
    monkeypatch.setattr(main, "INPUT_FOLDER", batch / "in")
    monkeypatch.setattr(main, "OUTPUT_FOLDER", batch / "out")
    assert main.main(["--check-recovery"]) == 0
    message = capsys.readouterr().out
    assert "Pending inputs: 1" in message and "Processed archives: 1" in message
    assert "passed" in message and "pending.json" not in message
    assert contents(batch) == before


def test_numbered_archive_and_interrupted_rename(batch: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = batch / "in" / "private-patient.json"
    write_rmg_file(source, {"patient_name": "Another name"})
    main.run_pipeline(source.parent, batch / "out")
    assert check(batch) == 0
    (batch / "in" / "private-patient.json.1.processed").rename(source)
    before = contents(batch)
    assert check(batch) == 1
    assert "Missing or unsafe archives from the last batch: 1" in capsys.readouterr().out
    assert contents(batch) == before


def test_interruption_markers_are_preserved_and_redacted(
    batch: Path, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    for folder in (batch / "in", batch / "out"):
        (folder / ".billing-lock").mkdir()
    for prefix in (".billing-backup-", ".billing-stage-"):
        leftover = batch / "out" / (prefix + "private-patient")
        leftover.mkdir()
        (leftover / "private-patient.json").write_bytes(b"James Carter")
    (batch / "out" / "private-patient.json.tmp").touch()
    before = contents(batch)
    assert check(batch) == 1
    captured = capsys.readouterr()
    message = captured.out + captured.err + caplog.text
    assert "Locks: 2. Staging: 1. Backups: 1. Temporary files: 1" in message
    assert "writer may be active" in message and "Preserve" in message
    for private in ("private-patient", "James Carter", str(batch)):
        assert private not in message
    assert contents(batch) == before


@pytest.mark.parametrize("name", [CONSOLIDATED_NAME, ERROR_NAME, PATIENT_VIEW_NAME, SUMMARY_NAME])
@pytest.mark.parametrize("damage", ["missing", "broken", "duplicate", "overflow"])
def test_damaged_reports_never_pass(batch: Path, name: str, damage: str, capsys: pytest.CaptureFixture[str]) -> None:
    path = batch / "out" / name
    if damage == "missing":
        path.unlink()
    elif damage == "broken":
        path.write_bytes(b'{"private-patient":')
    elif damage == "duplicate":
        path.write_bytes(b'{"generated_at_utc":"private-patient",' + path.read_bytes()[1:])
    else:
        path.write_bytes(b'{"private-patient":1e999,' + path.read_bytes()[1:])
    before = contents(batch)
    assert check(batch) == 1
    captured = capsys.readouterr()
    assert "private-patient" not in captured.out + captured.err
    assert "review required" in captured.out
    assert contents(batch) == before


@pytest.mark.parametrize(("name", "keys", "value"), [
    (ERROR_NAME, ("generated_at_utc",), "2001-01-01T00:00:00+00:00"),
    (ERROR_NAME, ("total_erroneous_records",), True),
    (ERROR_NAME, ("erroneous_records", 0, "record"), {"source_schema": "schema_rmg"}),
    (ERROR_NAME, ("erroneous_records", 0, "source_file"), "other.json"),
    (ERROR_NAME, ("erroneous_records", 0, "record", "record_id"), "other"),
    (PATIENT_VIEW_NAME, ("patients", 0, "claims", 0, "claim_id"), "other"),
    (SUMMARY_NAME, ("by_payer", 0, "remaining"), 0),
    (SUMMARY_NAME, ("totals", "claims"), True),
    (CONSOLIDATED_NAME, ("consolidated_billing_entries", 0, "internal_billing_id"), "wrong"),
    (CONSOLIDATED_NAME, ("etl_summary", "input_stats", 0, "processed_file"), "../private-patient.json.processed"),
    (CONSOLIDATED_NAME, ("etl_summary", "total_records_loaded"), True),
    (CONSOLIDATED_NAME, ("etl_summary", "claims_with_rejected_update"), True),
    (CONSOLIDATED_NAME, ("etl_summary", "replacements_applied"), 0.0),
    (CONSOLIDATED_NAME, ("etl_summary", "erroneous_records_filtered"), True),
    (CONSOLIDATED_NAME, ("etl_summary", "rebuilt"), 0),
])
def test_inconsistent_reports_require_review(
    batch: Path, name: str, keys: tuple[str | int, ...], value: object
) -> None:
    path = batch / "out" / name
    data = read(path)
    target = data
    for key in keys[:-1]:
        target = target[key]
    target[keys[-1]] = value
    path.write_text(json.dumps(data), encoding="utf-8")
    assert check(batch) == 1


def test_missing_rejected_update_cannot_hide_behind_saved_flag(batch: Path) -> None:
    path = batch / "out" / ERROR_NAME
    data = read(path)
    data["erroneous_records"] = []
    data["total_erroneous_records"] = 0
    path.write_text(json.dumps(data), encoding="utf-8")
    assert check(batch) == 1


def test_rejected_records_can_have_null_identifiers(batch: Path) -> None:
    write_rmg_file(batch / "in" / "other.json", {"entry_id": None, "claim_lifecycle_id": None})
    main.run_pipeline(batch / "in", batch / "out")
    assert check(batch) == 0


def test_archive_matching_respects_platform_case_rules(batch: Path) -> None:
    archive = next((batch / "in").glob("*.processed"))
    archive.rename(archive.with_name(archive.name.upper()))
    assert check(batch) == (0 if os.name == "nt" else 1)


def test_circular_folder_error_is_redacted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail_resolution(*folders: Path) -> None:
        raise RuntimeError("Symlink loop from private-patient")

    monkeypatch.setattr(recovery, "check_live_folders", fail_resolution)
    assert check(tmp_path) == 1
    message = capsys.readouterr().err
    assert "circular links" in message and "private-patient" not in message


@pytest.mark.parametrize("field", ["records_read", "records_after_file", "new_from_file", "unchanged_from_file"])
def test_batch_counts_must_reconcile(batch: Path, field: str) -> None:
    path = batch / "out" / CONSOLIDATED_NAME
    data = read(path)
    data["etl_summary"]["input_stats"][0][field] += 1
    path.write_text(json.dumps(data), encoding="utf-8")
    assert check(batch) == 1


def test_empty_archive_needs_review(batch: Path) -> None:
    next((batch / "in").glob("*.processed")).write_bytes(b"")
    assert check(batch) == 1


@pytest.mark.parametrize("kind", ["archive", "report", "pending"])
def test_recovery_refuses_linked_files(batch: Path, kind: str) -> None:
    if kind == "pending":
        path = batch / "in" / "new.json"
        path.touch()
    elif kind == "archive":
        path = next((batch / "in").glob("*.processed"))
    else:
        path = batch / "out" / SUMMARY_NAME
    (batch / "alias").hardlink_to(path)
    assert check(batch) == 1
    assert (batch / "alias").samefile(path)


@pytest.mark.skipif(os.name != "posix", reason="Uses POSIX symbolic links")
def test_linked_report_is_rejected_even_with_matching_contents(batch: Path) -> None:
    report = batch / "out" / PATIENT_VIEW_NAME
    target = report.rename(batch / "original")
    report.symlink_to(target)
    assert check(batch) == 1
    assert report.is_symlink() and report.samefile(target)


def test_concurrent_change_requires_recheck(
    batch: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    summarize = recovery.summarize

    def change_folder(rows: list[dict]) -> dict:
        (batch / "out" / ".billing-lock").mkdir()
        return summarize(rows)

    monkeypatch.setattr(recovery, "summarize", change_folder)
    assert check(batch) == 1
    assert "changed during inspection" in capsys.readouterr().out


def test_missing_folders_and_empty_output_are_inconclusive(tmp_path: Path) -> None:
    assert check(tmp_path) == 1
    assert not list(tmp_path.iterdir())
    for name in ("in", "out"):
        (tmp_path / name).mkdir()
    assert check(tmp_path) == 1


def test_unsafe_storage_stops_before_inspection(batch: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paths, "BASE_DIR", batch)
    monkeypatch.setattr(recovery, "_snapshot", lambda _: pytest.fail("inspected forbidden path"))
    assert check(batch) == 1


@pytest.mark.parametrize("args", [
    ["--sample"], ["--ui"], ["--dry-run"], ["--rebuild"], ["--retention-report", "1"],
    ["--input", "private"], ["--output", "private"],
])
def test_recovery_is_a_separate_action(args: list[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        main.main(["--check-recovery", *args])
    assert stop.value.code == 2
