import logging
from pathlib import Path

from etl.build_billing_summary import build_billing_summary
from etl.build_patient_claims_view import build_patient_view
from etl.etl_merge_medical_billing import staged_consolidation
from etl.paths import CONSOLIDATED_NAME, PATIENT_VIEW_NAME, SUMMARY_NAME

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
    with staged_consolidation(
        input_folder, output_folder, input_files, rebuild=rebuild, keep_input=keep_input, dry_run=dry_run
    ) as stage:
        if stage is None:
            return
        build_reports(stage)
    logger.info("Results are in %s", output_folder)


def build_reports(folder: Path) -> None:
    consolidated = folder / CONSOLIDATED_NAME
    build_patient_view(consolidated, folder / PATIENT_VIEW_NAME)
    build_billing_summary(consolidated, folder / SUMMARY_NAME)
