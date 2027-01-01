"""Offline, verified snapshots of the two billing directories on protected storage."""

import hashlib
import json
import os
import re
import secrets
import shutil
import stat
from pathlib import Path
from tempfile import TemporaryDirectory

from etl.diagnostics import BillingError
from etl.paths import (
    CONSOLIDATED_NAME, ERROR_NAME, PATIENT_VIEW_NAME, SUMMARY_NAME, check_storage, require_regular_file,
)
from etl.recovery import check_recovery
from etl.retention import ARCHIVE
from etl.run_files import lock_folder

REPORTS = {CONSOLIDATED_NAME, ERROR_NAME, PATIENT_VIEW_NAME, SUMMARY_NAME}


def check_directory(folder: Path) -> None:
    if not folder.is_absolute() or folder == folder.parent or ".." in folder.parts:
        raise BillingError("Choose an absolute, dedicated storage directory.")
    for part in (*reversed(folder.parents), folder):
        info = part.lstat()
        if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise BillingError("Storage directories must be local and free of links.")
    check_storage(folder)


def _inventory(root: Path, *, locked: bool = False) -> dict[str, str]:
    files = {}
    for name in ("input", "output"):
        folder = root / name
        check_directory(folder)
        for path in folder.iterdir():
            if locked and path.name == ".billing-lock":
                continue
            require_regular_file(path)
            if name == "input" and path.suffix.lower() != ".json" and not ARCHIVE.fullmatch(path.name):
                raise BillingError("Unexpected entry in billing inputs.")
            if name == "output" and path.name not in REPORTS:
                raise BillingError("Unexpected entry in billing outputs.")
            digest = hashlib.sha256()
            with path.open("rb") as source:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(block)
            files[f"{name}/{path.name}"] = f"{path.stat().st_mtime_ns}:{digest.hexdigest()}"
    return files


def _copy(source: Path, stage: Path, files: dict[str, str], *, locked: bool = False) -> None:
    for folder in ("input", "output"):
        (stage / folder).mkdir(mode=0o700)
    # Names come only from local directory enumeration, never from the manifest.
    for name in files:
        path = source / name
        require_regular_file(path)
        shutil.copyfile(path, stage / name)
        modified = path.stat().st_mtime_ns
        os.utime(stage / name, ns=(modified, modified))
    if _inventory(stage) != files or _inventory(source, locked=locked) != files:
        raise BillingError("Files changed during the copy.")
    if check_recovery(stage / "input", stage / "output"):
        raise BillingError("The copy failed recovery checks.")


def _manifest(dataset: str, files: dict[str, str]) -> bytes:
    return json.dumps({"dataset": dataset, "files": files}, sort_keys=True).encode("ascii")


def backup(root: Path, destination: Path, dataset: str) -> str:
    check_directory(root)
    check_directory(destination.parent)
    if destination.is_relative_to(root) or destination.exists():
        raise BillingError("Choose a new snapshot outside the data directory.")
    for folder in ("input", "output"):
        check_directory(root / folder)
    with lock_folder(root / "input"), lock_folder(root / "output"):
        files = _inventory(root, locked=True)
        with TemporaryDirectory(dir=destination.parent) as temp:
            stage = Path(temp) / "snapshot"
            stage.mkdir(mode=0o700)
            _copy(root, stage, files, locked=True)
            manifest = _manifest(dataset, files)
            (stage / "manifest.json").write_bytes(manifest)
            stage.rename(destination)
    return hashlib.sha256(manifest).hexdigest()


def restore(snapshot: Path, destination: Path, dataset: str, expected: str) -> None:
    check_directory(snapshot)
    check_directory(destination.parent)
    if destination.is_relative_to(snapshot) or destination.exists():
        raise BillingError("Restore only to a new directory outside the snapshot.")
    manifest = snapshot / "manifest.json"
    require_regular_file(manifest)
    files = _inventory(snapshot)
    actual = _manifest(dataset, files)
    digest = expected.lower()
    if (
        not re.fullmatch("[0-9a-f]{64}", digest)
        or not secrets.compare_digest(hashlib.sha256(actual).hexdigest(), digest)
        or manifest.read_bytes() != actual
    ):
        raise BillingError("Backup integrity or dataset check failed.")
    with TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp) / "restore"
        stage.mkdir(mode=0o700)
        _copy(snapshot, stage, files)
        stage.rename(destination)
