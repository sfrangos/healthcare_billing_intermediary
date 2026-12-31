import sys
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext


class BillingError(ValueError):
    """A diagnostic safe to show in a terminal without patient data or paths."""


class InputFileError(ValueError):
    def __init__(self, problem: str, filename: str, position: int) -> None:
        super().__init__(f"{problem} in input file: {filename}")
        self.diagnostic = f"{problem} in input file #{position} (sorted by name)."


def report_error(error: Exception) -> int:
    if isinstance(error, BillingError):
        message = str(error)
    elif isinstance(error, InputFileError):
        message = error.diagnostic
    elif isinstance(error, OSError):
        message = "Cannot access billing files. Check the folders, permissions and free space."
    else:
        message = "Billing run failed. Check the input format and earlier results."
    print(f"Error: {message}", file=sys.stderr)
    return 1


def run_step(action: Callable[[], object], lock: AbstractContextManager = nullcontext()) -> int:
    try:
        with lock:
            action()
    except (OSError, ValueError) as exc:
        return report_error(exc)
    return 0
