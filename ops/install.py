"""Install each verified release beside the previous one. Never change live data."""

import argparse
import hashlib
import re
import secrets
import shutil
import stat
import subprocess
import sys
from pathlib import Path, PurePosixPath
from uuid import uuid4
from zipfile import BadZipFile, ZipFile


def _check_archive_entries(bundle: ZipFile, stage: Path) -> None:
    stage_root = stage.resolve()
    for info in bundle.infolist():
        # Python's zipfile normalizes '\' to '/' in filename on Windows, so inspect orig_filename too.
        for name in (info.orig_filename, info.filename):
            parts = PurePosixPath(name).parts
            if (
                not name or "\\" in name or name.startswith("/")
                or ".." in parts or any(":" in part for part in parts)
            ):
                raise ValueError("Unsafe archive entry")
        file_type = stat.S_IFMT(info.external_attr >> 16)
        if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise ValueError("Unsafe archive entry")
        if not (stage / info.filename).resolve().is_relative_to(stage_root):
            raise ValueError("Unsafe archive entry")


def install(archive: Path, expected: str, releases: Path, approved_commit: str) -> Path:
    digest = expected.lower()
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("Archive checksum mismatch")
    with archive.open("rb") as source:
        if not secrets.compare_digest(hashlib.sha256(source.read()).hexdigest(), digest):
            raise ValueError("Archive checksum mismatch")
        with ZipFile(source) as bundle:
            commit = bundle.comment.decode("ascii")
            if not re.fullmatch("[0-9a-f]{40}", commit) or commit != approved_commit:
                raise ValueError("Release identifier mismatch")
            target = releases / commit
            if target.exists():
                raise FileExistsError("Release already installed")
            # Inherit the release directory's read-only operator ACL on Windows.
            stage = releases / f".install-{uuid4()}"
            stage.mkdir()
            try:
                _check_archive_entries(bundle, stage)
                bundle.extractall(stage)
                subprocess.run([sys.executable, "-I", "-B", stage / "workstation.py", "self-test"], check=True)
                stage.rename(target)
            except BaseException:
                shutil.rmtree(stage)
                raise
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("releases", type=Path)
    parser.add_argument("commit")
    args = parser.parse_args()
    try:
        installed = install(args.archive, args.sha256, args.releases, args.commit)
    except (OSError, ValueError, BadZipFile, subprocess.CalledProcessError):
        sys.exit("Installation failed. Check the commit, digest, release directory, Python and synthetic test.")
    print(f"Installed release {installed.name}")
