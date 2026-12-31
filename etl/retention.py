"""Read-only inventory for the data owner's retention review."""

import re
import time
from pathlib import Path

from etl.diagnostics import BillingError

ARCHIVE = re.compile(r".+\.json(?:\.[0-9]+)?\.processed", re.IGNORECASE | re.DOTALL)


def archive_counts(folder: Path, days: int) -> tuple[int, int]:
    if days <= 0:
        raise BillingError("Retention review requires a positive number of days.")
    cutoff = time.time_ns() - days * 86400 * 1_000_000_000
    total = due = 0
    for path in folder.iterdir():
        if ARCHIVE.fullmatch(path.name) and not path.is_symlink() and path.is_file():
            total += 1
            if path.stat().st_mtime_ns <= cutoff:
                due += 1
    return total, due
