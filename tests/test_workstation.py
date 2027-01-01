import hashlib
import json
import subprocess
import sys
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from uuid import UUID
from zipfile import ZipFile

import pytest

import workstation
from etl import audit
from etl.diagnostics import BillingError
from ops.install import install
from ops.package import FILES
from tests.helpers import write_rmg_file

DATASET = UUID("1ca07e56-b7bf-4201-9a59-71f334793450")


def test_packaged_self_test_and_file_allowlist() -> None:
    workstation.self_test()
    assert len(FILES) == len(set(FILES))
    assert [name for name in FILES if name.endswith(".json")] == ["sample_data/sample_billing_file.json"]
    assert all((workstation.BASE_DIR / name).is_file() for name in FILES)
    assert not any(name.startswith(("tests/", ".git", "billing_")) for name in FILES)


@pytest.mark.parametrize("change", [
    {"operator": "Everyone"}, {"operator": None}, {"dataset": "private name"}, {"dataset": str(UUID(int=0))},
    {"data": []}, {"password": "secret"},
])
def test_site_requires_explicit_operator_and_dataset(tmp_path: Path, change: dict) -> None:
    config = {"data": "data", "vault": "vault", "operator": "S-1-5-21-123-234-345-1001", "dataset": str(DATASET)}
    path = tmp_path / "site.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    assert workstation.read_site(tmp_path) == (Path("data"), Path("vault"), DATASET, config["operator"])
    path.write_text(json.dumps({**config, **change}), encoding="utf-8")
    with pytest.raises(ValueError):
        workstation.read_site(tmp_path)


@pytest.mark.parametrize(("action", "summary"), [
    ("preview", "Dry run, nothing was changed"), ("import", "Saved billing results"),
])
def test_operator_sees_counts_without_private_details(tmp_path: Path, action: str, summary: str) -> None:
    inputs = tmp_path / "input"
    inputs.mkdir()
    source = inputs / "private-name.json"
    write_rmg_file(source, {}, {"patient_id": None})
    # A fresh process has no pytest logging handlers.
    script = """
import sys
from pathlib import Path
import workstation

workstation.preflight = lambda admin: (Path(sys.argv[1]), None, None)
workstation.event_log = lambda dataset: None
sys.exit(workstation.main([sys.argv[2]]))
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path), action],
        cwd=workstation.BASE_DIR, text=True, capture_output=True, check=True,
    )
    output = result.stdout + result.stderr
    assert summary in output
    assert "1 consolidated, 1 erroneous" in output
    assert "private-name" not in output and "James Carter" not in output and str(tmp_path) not in output
    assert source.exists() == (action == "preview")
    assert (tmp_path / "output").exists() == (action == "import")


def test_operator_flow_and_redacted_failed_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "data"
    vault = tmp_path / "vault"
    vault.mkdir()
    (root / "input").mkdir(parents=True)
    (root / "output").mkdir()
    events = []
    monkeypatch.setattr(workstation, "preflight", lambda admin: (root, vault, DATASET))
    monkeypatch.setattr(workstation, "event_log", lambda dataset: lambda a, o: events.append((a, o)))
    write_rmg_file(root / "input/private-name.json", {})
    for action in ("preview", "import", "verify", "backup"):
        assert workstation.main([action]) == 0
        assert events[-2:] == [(action, "started"), (action, "completed")]
    snapshot, = vault.iterdir()
    digest = hashlib.sha256((snapshot / "manifest.json").read_bytes()).hexdigest()
    assert workstation.main(["restore", "--snapshot", snapshot.name, "--digest", digest]) == 0
    assert len(list(root.glob("restore-*"))) == 1
    assert workstation.main(["restore", "--snapshot", snapshot.name, "--digest", "private-name"]) == 1
    assert events[-1] == ("restore", "failed")
    captured = capsys.readouterr()
    assert "private-name" not in captured.out + captured.err
    assert str(tmp_path) not in captured.err


def test_audit_is_required_before_work(monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable(*args, **kwargs):
        assert kwargs["env"]["HBI_DATASET"] == str(DATASET)
        assert kwargs["env"]["HBI_ACTION"] == "import"
        assert kwargs["env"]["HBI_OUTCOME"] == "started"
        raise OSError("sensitive path")

    monkeypatch.setattr(audit, "powershell", lambda: "powershell")
    monkeypatch.setattr(subprocess, "run", unavailable)
    with pytest.raises(BillingError, match="Audit unavailable") as exc:
        with audit.audited(audit.event_log(DATASET), "import"):
            pytest.fail("Ran without an audit record")
    assert "sensitive" not in str(exc.value)


def test_failed_preflight_never_imports(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def deny(admin):
        raise ValueError("private config")

    monkeypatch.setattr(workstation, "preflight", deny)
    monkeypatch.setattr(workstation, "run_pipeline", lambda *args: pytest.fail("import started"))
    assert workstation.main(["import"]) == 1
    assert "private config" not in capsys.readouterr().err


@pytest.mark.parametrize("args", [["restore"], ["restore", "--snapshot", "../private-name"], ["import", "--digest", "x"]])
def test_invalid_arguments_are_redacted(args: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        workstation.main(args)
    assert exc.value.code == 2
    assert "private-name" not in capsys.readouterr().err


def test_installer_preserves_previous_version_on_failure(tmp_path: Path) -> None:
    previous = tmp_path / ("a" * 40)
    previous.mkdir()
    archive = tmp_path / "release.zip"
    target = tmp_path / ("b" * 40)
    for code in (1, 0):
        with ZipFile(archive, "w") as bundle:
            bundle.comment = target.name.encode()
            bundle.writestr("workstation.py", f"raise SystemExit({code})")
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        with pytest.raises(ValueError, match="checksum"):
            install(archive, "0" * 64, tmp_path, target.name)
        with pytest.raises(ValueError, match="identifier mismatch"):
            install(archive, digest, tmp_path, previous.name)
        if code:
            with pytest.raises(subprocess.CalledProcessError):
                install(archive, digest, tmp_path, target.name)
            assert not target.exists()
        else:
            assert install(archive, digest, tmp_path, target.name) == target
            with pytest.raises(FileExistsError):
                install(archive, digest, tmp_path, target.name)
        assert previous.is_dir()


@pytest.mark.parametrize("bad_entry", ["../escape.py", "sub\\file.py", "symlink"])
def test_installer_rejects_unsafe_archive_entries(tmp_path: Path, bad_entry: str) -> None:
    from zipfile import ZipInfo

    archive = tmp_path / "unsafe.zip"
    commit = "c" * 40
    with ZipFile(archive, "w") as bundle:
        bundle.comment = commit.encode()
        if bad_entry == "symlink":
            info = ZipInfo("link.py")
            info.external_attr = 0o120777 << 16
            bundle.writestr(info, "/etc/passwd")
        else:
            info = ZipInfo("placeholder.py")
            info.filename = bad_entry
            bundle.writestr(info, "print('x')")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="Unsafe archive entry"):
        install(archive, digest, tmp_path, commit)
    assert not (tmp_path / commit).exists()


def test_preflight_checks_releases_directory_before_reading_site(monkeypatch: pytest.MonkeyPatch) -> None:
    releases = PureWindowsPath("C:/BillingReleases")
    calls: list[str] = []
    monkeypatch.setattr(workstation, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(workstation, "BASE_DIR", releases / "release")
    flags = SimpleNamespace(isolated=1)
    monkeypatch.setattr(workstation, "sys", SimpleNamespace(flags=flags, dont_write_bytecode=True))

    def fail_dir(folder: PureWindowsPath) -> None:
        calls.append(str(folder))
        raise BillingError("Release directory rejected.")

    def fail_site(folder: PureWindowsPath) -> tuple:
        pytest.fail("read_site ran before check_directory(releases)")

    monkeypatch.setattr(workstation, "check_directory", fail_dir)
    monkeypatch.setattr(workstation, "read_site", fail_site)
    with pytest.raises(BillingError, match="Release directory rejected"):
        workstation.preflight(False)
    assert calls == [str(releases)]


def test_ui_port_conflict_reports_clean_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(workstation, "preflight", lambda admin: (tmp_path, tmp_path / "vault", DATASET))
    monkeypatch.setattr(workstation, "event_log", lambda dataset: None)

    def busy_port(*args: object) -> None:
        raise OSError("address already in use")

    monkeypatch.setattr(workstation.server, "PageServer", busy_port)
    assert workstation.main(["ui"]) == 1
    assert "unavailable" in capsys.readouterr().err
