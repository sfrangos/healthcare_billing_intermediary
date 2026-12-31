import logging
from pathlib import Path

from etl.build_billing_summary import build_billing_summary
from etl.build_patient_claims_view import build_patient_view
from etl.etl_merge_medical_billing import build_consolidated
from etl.paths import PATIENT_VIEW_NAME, SUMMARY_NAME

logger = logging.getLogger(__name__)


def run_pipeline(
    input_folder: Path,
    output_folder: Path,
    input_files: list[str] | None = None,
    *,
    rebuild: bool = False,
    keep_input: bool = False,
    dry_run: bool = False,
) -> None:
    """Consolidate the input files, then build the patient view and the summary."""
    consolidated_path = build_consolidated(
        input_folder, output_folder, input_files, rebuild=rebuild, keep_input=keep_input, dry_run=dry_run
    )
    if dry_run:
        return
    build_patient_view(consolidated_path, output_folder / PATIENT_VIEW_NAME)
    build_billing_summary(consolidated_path, output_folder / SUMMARY_NAME)
    logger.info("Results are in %s", output_folder)
