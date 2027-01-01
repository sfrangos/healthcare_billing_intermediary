"""Read-only inventory for the data owner's retention review."""

import re
import stat
import time
from pathlib import Path

from etl.diagnostics import BillingError

ARCHIVE = re.compile(r".+\.json(?:\.[0-9]+)?\.processed", re.IGNORECASE | re.DOTALL)


def archive_counts(folder: Path, days: int) -> tuple[int, int]:
    if days <= 0:
        raise BillingError("Retention review requires a positive number of days.")
    cutoff = time.time_ns() - days * 86400 * 1_000_000_000
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    total = due = 0
    for path in folder.iterdir():
        if not ARCHIVE.fullmatch(path.name):
            continue
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or getattr(info, "st_file_attributes", 0) & reparse:
            continue
        total += 1
        if info.st_mtime_ns <= cutoff:
            due += 1
    return total, due
