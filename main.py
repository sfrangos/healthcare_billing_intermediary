import argparse
import logging
import sys
from pathlib import Path

from etl.build_billing_summary import build_billing_summary
from etl.build_patient_claims_view import build_patient_view
from etl.etl_merge_medical_billing import build_consolidated
from etl.paths import (
    INPUT_FOLDER,
    OUTPUT_FOLDER,
    PATIENT_VIEW_NAME,
    SAMPLE_INPUT_FOLDER,
    SAMPLE_OUTPUT_FOLDER,
    SUMMARY_NAME,
)

logger = logging.getLogger(__name__)


def parse_arguments(arguments: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Combine medical billing files into one list of claims, a patient view and a summary."
    )
    parser.add_argument("--input", type=Path, help=f"folder with the .json files to read (default: {INPUT_FOLDER.name})")
    parser.add_argument("--output", type=Path, help=f"folder for the results (default: {OUTPUT_FOLDER.name})")
    parser.add_argument("--rebuild", action="store_true", help="ignore earlier results and start over")
    parser.add_argument("--dry-run", action="store_true", help="show the counts without changing any file")
    parser.add_argument("--sample", action="store_true", help="run on the made-up claims in sample_data")
    options = parser.parse_args(arguments)
    if options.sample and (options.input or options.output):
        parser.error("--sample cannot be used with --input or --output")
    return options


def run_pipeline(
    input_folder: Path, output_folder: Path, *, rebuild: bool = False, keep_input: bool = False, dry_run: bool = False
) -> None:
    consolidated_path = build_consolidated(
        input_folder, output_folder, rebuild=rebuild, keep_input=keep_input, dry_run=dry_run
    )
    if dry_run:
        return
    build_patient_view(consolidated_path, output_folder / PATIENT_VIEW_NAME)
    build_billing_summary(consolidated_path, output_folder / SUMMARY_NAME)
    logger.info("Results are in %s", output_folder)


def main(arguments: list[str] | None = None) -> int:
    options = parse_arguments(arguments)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
    try:
        if options.sample:
            run_pipeline(
                SAMPLE_INPUT_FOLDER, SAMPLE_OUTPUT_FOLDER, rebuild=True, keep_input=True, dry_run=options.dry_run
            )
        else:
            run_pipeline(
                options.input or INPUT_FOLDER,
                options.output or OUTPUT_FOLDER,
                rebuild=options.rebuild,
                dry_run=options.dry_run,
            )
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
