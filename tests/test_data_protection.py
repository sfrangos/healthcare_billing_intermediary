import logging
import os
import subprocess
import time
from pathlib import Path

import pytest

import main
from db.postgres_connection import build_connection_kwargs
from etl import paths
from etl.paths import BASE_DIR, check_storage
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
    assert not is_ignored("sample_data/input/claims.json")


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
