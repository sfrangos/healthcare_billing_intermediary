import logging
import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import pytest

import main
from db import load_claims, postgres_connection, query_patients, setup_database
from db.postgres_connection import build_connection_kwargs
from etl import etl_merge_medical_billing as merge
from etl import paths, run_files, samples
from etl.paths import BASE_DIR, check_storage
from etl.retention import ARCHIVE, archive_counts
from tests.helpers import write_rmg_file
from ui.server import add_files


def is_ignored(path: str) -> bool:
    result = subprocess.run(["git", "check-ignore", "-q", "--no-index", path], cwd=BASE_DIR, check=False)
    if result.returncode > 1:
        pytest.skip("not a Git checkout")
    return result.returncode == 0


@pytest.mark.parametrize(
    "path",
    [
        "reports/private.JSON",
        ".env.production",
        "logs/billing.log",
        "staging/patients.json",
        "billing_input_files/claims.json",
        "billing_input_files/claims.json.processed",
        "billing_input_files/march/claims.csv",
        "billing_output_files/medical_billing_consolidated.json",
    ],
)
def test_git_ignores_real_data(path: str) -> None:
    assert is_ignored(path)


def test_git_keeps_the_folders_and_samples() -> None:
    assert not is_ignored("billing_input_files/.gitkeep")
    assert not is_ignored("sample_data/sample_billing_file.json")
    assert is_ignored("sample_data/input/claims.json")
    assert is_ignored("sample_data/output/private.json")


def test_default_storage_is_outside_checkout() -> None:
    for folder in (paths.INPUT_FOLDER, paths.OUTPUT_FOLDER):
        assert folder.parent == paths.DATA_ROOT
        assert not folder.resolve().is_relative_to(BASE_DIR)


def test_git_or_synced_storage_is_refused_before_writing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").touch()
    sync = tmp_path / "cloud"
    monkeypatch.setenv("OneDrive", str(sync))
    for folder in (repo, sync, BASE_DIR):
        with pytest.raises(ValueError, match="Git|OneDrive"):
            add_files({"file.json": b"{}"}, tmp_path / "in", folder / "reports")
        assert not (tmp_path / "in").exists()
    with pytest.raises(ValueError, match="Git"):
        check_storage(paths.SAMPLE_OUTPUT_FOLDER)


def test_legacy_files_stop_default_run_without_moving_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paths, "BASE_DIR", tmp_path)
    old = tmp_path / "billing_output_files"
    old.mkdir()
    (old / ".gitkeep").touch()
    paths.check_legacy_folders()
    data = old / "old.json"
    data.write_bytes(b"unchanged")
    with pytest.raises(ValueError, match="PRIVACY.md"):
        paths.check_legacy_folders()
    assert data.read_bytes() == b"unchanged"


@pytest.mark.skipif(os.name != "posix", reason="Windows controls access with ACLs")
def test_new_storage_is_private_even_with_permissive_umask(tmp_path: Path) -> None:
    inputs, outputs = tmp_path / "private" / "in", tmp_path / "private" / "out"
    old = os.umask(0)
    try:
        add_files({"test.json": b'{"billing_entries":[]}'}, inputs, outputs)
    finally:
        os.umask(old)
    for path in (inputs.parent, inputs, outputs, *inputs.iterdir(), *outputs.iterdir()):
        assert path.stat().st_mode & 0o077 == 0


@pytest.mark.parametrize("broken", [True, False])
def test_cli_diagnostics_omit_names_and_paths(
    tmp_path: Path, broken: bool, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    secret = "James-Carter-1984-03-12-I10"
    inputs = tmp_path / secret
    inputs.mkdir()
    path = inputs / f"{secret}.json"
    if broken:
        path.write_bytes(b"{bad")
    else:
        write_rmg_file(path, {})
    with caplog.at_level(logging.INFO):
        assert main.main(["--input", str(inputs), "--output", str(tmp_path / f"out-{secret}")]) == int(broken)
    captured = capsys.readouterr()
    assert secret not in caplog.text + captured.err + captured.out
    if broken:
        assert "Malformed JSON in input file #1" in captured.err
    else:
        assert "1 valid" in caplog.text


def test_retention_report_excludes_pending_files_and_never_deletes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("private.json.1.processed", "private.JSON.processed", "private.json", "other.processed"):
        path = tmp_path / name
        path.write_bytes(b"old")
        old = time.time() - 31 * 86400
        os.utime(path, (old, old))
    (tmp_path / "new.json.processed").write_bytes(b"new")
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    assert main.main(["--retention-report", "30", "--input", str(tmp_path)]) == 0
    output = capsys.readouterr().out
    assert "Processed files: 3" in output and "days ago: 2" in output and "private" not in output
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


@pytest.mark.parametrize("options", [["0"], ["-1"], ["10", "--rebuild"], ["10", "--ui"]])
def test_retention_review_cannot_process_claims(options: list[str]) -> None:
    with pytest.raises(SystemExit):
        main.main(["--retention-report", *options])


@pytest.mark.parametrize(("host", "address"), [("db.example", ""), ("localhost", "192.0.2.1"), ("db1,db2", "")])
def test_remote_database_requires_verified_tls(
    host: str, address: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PGHOST", host)
    monkeypatch.setenv("PGHOSTADDR", address)
    monkeypatch.delenv("PGSSLMODE", raising=False)
    assert build_connection_kwargs()["sslmode"] == "verify-full"
    for mode in ("disable", "prefer", "require", "verify-ca"):
        monkeypatch.setenv("PGSSLMODE", mode)
        with pytest.raises(ValueError, match="verify-full"):
            build_connection_kwargs()


@pytest.mark.parametrize("change", ["extra", "modified", "missing"])
def test_only_bundled_inputs_can_rebuild_tracked_samples(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    inputs = tmp_path / "input"
    inputs.mkdir()
    for original in paths.SAMPLE_INPUT_FOLDER.glob("*.json"):
        (inputs / original.name).write_bytes(original.read_bytes())
    for module in (main, merge, samples):
        monkeypatch.setattr(module, "SAMPLE_INPUT_FOLDER", inputs)
    output = tmp_path / "output"
    for module in (main, merge):
        monkeypatch.setattr(module, "SAMPLE_OUTPUT_FOLDER", output)
    assert main.main(["--sample"]) == 0
    previous = {p.name: p.read_bytes() for p in output.iterdir()}
    first = next(inputs.glob("*.json"))
    if change == "missing":
        first.unlink()
    else:
        write_rmg_file(inputs / "extra.json" if change == "extra" else first, {})
    assert main.main(["--sample"]) == 1
    assert {p.name: p.read_bytes() for p in output.iterdir()} == previous


@pytest.mark.parametrize("flag", ["--input", "--output"])
@pytest.mark.parametrize("mode", [[], ["--ui"], ["--rebuild"]])
def test_custom_folders_must_be_paired(tmp_path: Path, flag: str, mode: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main.main([*mode, flag, str(tmp_path)])
    assert exc.value.code == 2
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("kind", ["archive", "report"])
def test_linked_targets_leave_files_untouched(tmp_path: Path, kind: str) -> None:
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()
    outputs.mkdir()
    source, other = inputs / "claims.json", tmp_path / "other"
    write_rmg_file(source, {})
    original = source.read_bytes()
    other.write_bytes(original)
    target = inputs / "claims.json.processed" if kind == "archive" else outputs / paths.SUMMARY_NAME
    target.hardlink_to(other)
    with pytest.raises(ValueError, match="links"):
        main.run_pipeline(inputs, outputs, rebuild=True)
    assert target.samefile(other)
    assert other.read_bytes() == source.read_bytes() == original
    assert list(outputs.iterdir()) == ([target] if kind == "report" else [])


@pytest.mark.parametrize("command", [main.main, query_patients.main, load_claims.main])
def test_bad_arguments_are_redacted(
    command: Callable[[list[str]], int], capsys: pytest.CaptureFixture[str]
) -> None:
    secret = "private-patient-id"
    with pytest.raises(SystemExit):
        command(["--retention-report", secret])
    assert secret not in capsys.readouterr().err


def test_show_details_cannot_be_abbreviated() -> None:
    with pytest.raises(SystemExit):
        query_patients.main(["--show"])


@pytest.mark.parametrize("command", [postgres_connection.main, setup_database.main])
def test_invalid_db_configuration_does_not_echo_values(
    command: Callable[[], int], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PGPORT", "synthetic-private-value")
    assert command() == 1
    captured = capsys.readouterr()
    assert "synthetic-private-value" not in captured.out + captured.err
    assert "Traceback" not in captured.err


def test_reports_check_migration_before_locking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paths, "BASE_DIR", tmp_path)
    legacy = tmp_path / paths.INPUT_FOLDER.name
    legacy.mkdir()
    (legacy / "pending.json").touch()
    monkeypatch.setattr(run_files, "lock_folder", lambda _: pytest.fail("lock taken before validation"))
    assert run_files.run_report(lambda: pytest.fail("report started")) == 1


def test_retention_handles_very_large_thresholds_and_multiline_names(tmp_path: Path) -> None:
    assert ARCHIVE.fullmatch("first\nlast.json.processed")
    (tmp_path / "claims.json.processed").touch()
    assert archive_counts(tmp_path, 10**310) == (1, 0)


def test_connection_service_settings_do_not_downgrade_tls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PGSERVICE", "billing")
    monkeypatch.setenv("PGHOST", "localhost")
    monkeypatch.delenv("PGSSLMODE", raising=False)
    assert build_connection_kwargs()["sslmode"] == "verify-full"


def test_sample_run_cannot_update_the_default_ledger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(merge, "OUTPUT_FOLDER", tmp_path)
    with pytest.raises(ValueError, match="separate output"):
        main.run_pipeline(paths.SAMPLE_INPUT_FOLDER, tmp_path, keep_input=True)


def test_unexpected_ledger_errors_are_redacted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def invalid_report(*args: object) -> None:
        raise ValueError("synthetic-private-value")

    inputs, outputs = tmp_path / "input", tmp_path / "output"
    inputs.mkdir()
    outputs.mkdir()
    write_rmg_file(inputs / "claims.json", {})
    for name in (paths.CONSOLIDATED_NAME, paths.ERROR_NAME):
        (outputs / name).touch()
    monkeypatch.setattr(merge, "read_consolidated", invalid_report)
    assert main.main(["--input", str(inputs), "--output", str(outputs)]) == 1
    message = capsys.readouterr().err
    assert "synthetic-private-value" not in message and "--rebuild" in message


def test_deeply_nested_report_fails_without_a_traceback(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "private-name.json"
    path.write_bytes(b"[" * 10000 + b"]" * 10000)
    assert load_claims.main([str(path)]) == 1
    error = capsys.readouterr().err
    assert "nothing was loaded" in error
    assert "private-name" not in error and str(tmp_path) not in error


def test_truncated_batch_cannot_be_loaded_as_empty(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "private-name.json"
    path.write_bytes(
        b'{"etl_summary":{"target_schema_version":"3.5","total_transactions":0,"total_records_loaded":1},'
        b'"consolidated_billing_entries":[]}'
    )
    assert load_claims.main([str(path)]) == 1
    error = capsys.readouterr().err
    assert "record count" in error and "private-name" not in error
