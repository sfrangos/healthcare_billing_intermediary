from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
INPUT_FOLDER = BASE_DIR / "billing_input_files"
OUTPUT_FOLDER = BASE_DIR / "billing_output_files"

CONSOLIDATED_FILE = OUTPUT_FOLDER / "medical_billing_consolidated.json"
ERROR_FILE = OUTPUT_FOLDER / "medical_billing_erroneous.json"
PATIENT_VIEW_FILE = OUTPUT_FOLDER / "medical_billing_patient_view.json"
