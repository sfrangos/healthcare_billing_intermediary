"""Install each verified release beside the previous one. Never change live data."""

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4
from zipfile import BadZipFile, ZipFile


def install(archive: Path, expected: str, releases: Path, approved_commit: str) -> Path:
    with archive.open("rb") as source:
        if hashlib.sha256(source.read()).hexdigest() != expected.lower():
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
