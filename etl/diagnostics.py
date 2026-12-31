import argparse
import sys
from collections.abc import Callable
from typing import NoReturn


class BillingParser(argparse.ArgumentParser):
    """Do not echo unrecognized arguments or failed conversions into terminal logs."""

    def __init__(self, description: str) -> None:
        super().__init__(description=description, allow_abbrev=False)

    def error(self, message: str) -> NoReturn:
        super().error("Invalid arguments. Use --help to see the accepted options.")


class BillingError(ValueError):
    """A diagnostic safe to show in a terminal without patient data or paths."""


class UploadError(ValueError):
    """A file-specific message for the authenticated operator only."""


class InputFileError(UploadError):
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


def run_step(action: Callable[[], object]) -> int:
    try:
        action()
    except (OSError, ValueError) as exc:
        return report_error(exc)
    return 0
