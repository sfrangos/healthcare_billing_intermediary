import os
from pathlib import Path

from etl.diagnostics import BillingError

BASE_DIR = Path(__file__).resolve().parent.parent

DATA_ROOT = Path.home() / ".healthcare_billing_intermediary"
INPUT_FOLDER = DATA_ROOT / "billing_input_files"
OUTPUT_FOLDER = DATA_ROOT / "billing_output_files"
SAMPLE_INPUT_FOLDER = BASE_DIR / "sample_data" / "input"
SAMPLE_OUTPUT_FOLDER = BASE_DIR / "sample_data" / "output"
SAMPLE_BILLING_FILE = BASE_DIR / "sample_data" / "sample_billing_file.json"

CONSOLIDATED_NAME = "medical_billing_consolidated.json"
ERROR_NAME = "medical_billing_erroneous.json"
PATIENT_VIEW_NAME = "medical_billing_patient_view.json"
SUMMARY_NAME = "medical_billing_summary.json"


def check_storage(folder: Path) -> None:
    resolved = folder.resolve()
    if resolved.is_relative_to(BASE_DIR) or any((p / ".git").exists() for p in (resolved, *resolved.parents)):
        raise BillingError("Choose a billing folder outside the project and other Git checkouts.")
    for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        root = os.environ.get(key)
        if root and resolved.is_relative_to(Path(root).resolve()):
            raise BillingError("Choose a billing folder outside OneDrive.")
    if os.name == "posix" and resolved.exists():
        for parent in (resolved, *resolved.parents):
            info = parent.stat()
            if info.st_uid == os.getuid() and not info.st_mode & 0o077:
                break
        else:
            raise BillingError("Use a private billing directory owned by your account with permissions 0700.")


def check_legacy_folders() -> None:
    for name in (INPUT_FOLDER.name, OUTPUT_FOLDER.name):
        folder = BASE_DIR / name
        if folder.is_dir() and any(p.name != ".gitkeep" for p in folder.iterdir()):
            raise BillingError("Earlier billing files still exist in the project. Follow the migration steps in PRIVACY.md.")


def private_folder(folder: Path) -> None:
    if folder == folder.parent:
        raise BillingError("Choose a dedicated billing directory.")
    if not folder.parent.exists():
        private_folder(folder.parent)
    folder.mkdir(mode=0o700, exist_ok=True)
