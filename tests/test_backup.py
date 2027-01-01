import os
from pathlib import Path

import pytest

from etl import backup as snapshots
from etl.backup import backup, restore
from etl.diagnostics import BillingError
from etl.paths import SUMMARY_NAME
from etl.pipeline import run_pipeline
from tests.helpers import write_rmg_file


@pytest.fixture
def data(tmp_path: Path) -> Path:
    root = tmp_path / "live"
    inputs = root / "input"
    inputs.mkdir(parents=True)
    for amount in (10, 20):
        write_rmg_file(inputs / "payment.json", {"patient_paid": amount, "remaining_balance": 175 - amount})
        run_pipeline(inputs, root / "output")
    write_rmg_file(inputs / "pending.json", {})
    return root


def contents(root: Path) -> dict[Path, tuple[bytes, int]]:
    return {p.relative_to(root): (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}


def test_restore_preserves_pending_files_numbered_archives_and_dates(data: Path, tmp_path: Path) -> None:
    original = contents(data)
    snapshot = tmp_path / "snapshot"
    digest = backup(data, snapshot, "a")
    assert original == contents(data)
    assert (snapshot / "input/payment.json.1.processed").exists()
    restored = data / "restore"
    restore(snapshot, restored, "a", digest)
    assert contents(restored) == original
    restore(snapshot, data / "restore_upper", "a", digest.upper())
    assert contents(data / "restore_upper") == original
    with pytest.raises(BillingError):
        restore(snapshot, data, "a", digest)
    with pytest.raises(BillingError):
        backup(data, snapshot, "a")
    assert contents(restored) == original


@pytest.mark.parametrize("damage", ["content", "time", "missing", "extra", "manifest", "dataset", "digest", "locked"])
def test_restore_rejects_tampering_and_wrong_dataset(data: Path, tmp_path: Path, damage: str) -> None:
    snapshot, target = tmp_path / "snapshot", tmp_path / "target"
    digest = backup(data, snapshot, "a")
    path = snapshot / "input/payment.json.processed"
    if damage == "content":
        path.write_bytes(b"changed")
    elif damage == "time":
        os.utime(path, (10, 10))
    elif damage == "missing":
        path.unlink()
    elif damage == "extra":
        (snapshot / "input/extra.json").touch()
    elif damage == "manifest":
        (snapshot / "manifest.json").write_bytes(b'{"../../unexpected":"secret"}')
    elif damage == "digest":
        digest = "0" * 64
    elif damage == "locked":
        (snapshot / "output/.billing-lock").mkdir()
    with pytest.raises(BillingError):
        restore(snapshot, target, "b" if damage == "dataset" else "a", digest)
    assert not target.exists()
    assert not (tmp_path / "unexpected").exists()


@pytest.mark.parametrize("damage", ["locked", "report", "archive", "unknown", "linked", "changing", "nested"])
def test_bad_backup_never_publishes_or_removes_live_data(
    data: Path, tmp_path: Path, damage: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    dest = tmp_path / "copy"
    output = data / "output"
    if damage == "locked":
        (output / ".billing-lock").mkdir()
    elif damage == "report":
        (output / SUMMARY_NAME).write_bytes(b"{}")
    elif damage == "archive":
        (data / "input/payment.json.1.processed").unlink()
    elif damage == "unknown":
        (data / "input/other.txt").touch()
    elif damage == "linked":
        (data / "input/linked.json").hardlink_to(data / "input/pending.json")
    elif damage == "nested":
        dest = data / "copy"
    else:
        copy = snapshots.shutil.copyfile

        def corrupt(source: Path, target: Path) -> None:
            copy(source, target)
            target.write_bytes(b"short copy")

        monkeypatch.setattr(snapshots.shutil, "copyfile", corrupt)
    before = contents(data)
    with pytest.raises(BillingError):
        backup(data, dest, "a")
    assert contents(data) == before
    assert not dest.exists()
    assert (output / ".billing-lock").exists() == (damage == "locked")
    assert not (data / "input/.billing-lock").exists()
