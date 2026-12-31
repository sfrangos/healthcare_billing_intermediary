"""Record workstation actions without copying billing data into diagnostics."""

import os
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from etl.diagnostics import BillingError

Audit = Callable[[str, str], None]


class AuditError(BillingError):
    """An operation cannot be accounted for in the workstation log."""


def powershell() -> str:
    return str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe")


_WRITE_EVENT = """
$ErrorActionPreference = 'Stop'
$actor = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$data = @{ actor = $actor; utc = [DateTime]::UtcNow.ToString('o'); dataset = $env:HBI_DATASET;
           action = $env:HBI_ACTION; outcome = $env:HBI_OUTCOME }
Write-EventLog -LogName Application -Source BillingIntermediary -EventId 1401 -EntryType Information -Message (
    ConvertTo-Json -InputObject $data -Compress
)
"""


def event_log(dataset: UUID) -> Audit:
    def write(action: str, outcome: str) -> None:
        env = dict(os.environ, HBI_DATASET=str(dataset), HBI_ACTION=action, HBI_OUTCOME=outcome)
        try:
            subprocess.run(
                [powershell(), "-NoProfile", "-NonInteractive", "-Command", _WRITE_EVENT],
                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15, check=True,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise AuditError("Audit unavailable. Stop work and verify the last operation before retrying.") from exc

    return write


@contextmanager
def audited(audit: Audit | None, action: str) -> Iterator[None]:
    if audit is None:
        yield
        return
    audit(action, "started")
    try:
        yield
    except BaseException:
        audit(action, "failed")
        raise
    audit(action, "completed")
