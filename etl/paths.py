from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

INPUT_FOLDER = BASE_DIR / "billing_input_files"
OUTPUT_FOLDER = BASE_DIR / "billing_output_files"
SAMPLE_INPUT_FOLDER = BASE_DIR / "sample_data" / "input"
SAMPLE_OUTPUT_FOLDER = BASE_DIR / "sample_data" / "output"
SAMPLE_BILLING_FILE = BASE_DIR / "sample_data" / "sample_billing_file.json"

CONSOLIDATED_NAME = "medical_billing_consolidated.json"
ERROR_NAME = "medical_billing_erroneous.json"
PATIENT_VIEW_NAME = "medical_billing_patient_view.json"
SUMMARY_NAME = "medical_billing_summary.json"
