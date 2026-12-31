import argparse
import logging
import sys
from pathlib import Path

from etl.diagnostics import BillingParser, report_error
from etl.paths import (
    INPUT_FOLDER, OUTPUT_FOLDER, SAMPLE_INPUT_FOLDER, SAMPLE_OUTPUT_FOLDER, check_legacy_folders, check_storage,
)
from etl.pipeline import run_pipeline
from etl.recovery import check_recovery
from etl.retention import archive_counts
from ui import server


def parse_arguments(arguments: list[str] | None) -> argparse.Namespace:
    parser = BillingParser(
        "Combine medical billing files into one list of claims, a patient view and a summary."
    )
    parser.add_argument("--input", type=Path, help=f"folder with the .json files to read (default: {INPUT_FOLDER.name})")
    parser.add_argument("--output", type=Path, help=f"folder for the results (default: {OUTPUT_FOLDER.name})")
    parser.add_argument("--rebuild", action="store_true", help="ignore earlier results and start over")
    parser.add_argument("--dry-run", action="store_true", help="show the counts without changing any file")
    parser.add_argument("--sample", action="store_true", help="run on the made-up claims in sample_data")
    parser.add_argument("--ui", action="store_true", help="open a page in your browser to add files and see the results")
    parser.add_argument("--check-recovery", action="store_true", help="check a completed billing run without changing files")
    parser.add_argument("--retention-report", type=int, metavar="DAYS", help="count old processed files without deleting them")
    options = parser.parse_args(arguments)
    if options.check_recovery and (
        options.ui or options.sample or options.dry_run or options.rebuild or options.retention_report is not None
    ):
        parser.exit(2, "Use --check-recovery alone or with both --input and --output.\n")
    if options.retention_report is not None and (
        options.retention_report <= 0 or options.sample or options.ui or options.rebuild or options.dry_run or options.output
    ):
        parser.exit(2, "--retention-report needs positive days and only accepts --input\n")
    if options.retention_report is None and bool(options.input) != bool(options.output):
        parser.exit(2, "Use --input and --output together for custom billing folders.\n")
    if options.sample and (options.input or options.output):
        parser.exit(2, "--sample cannot be used with --input or --output\n")
    if options.ui and (options.sample or options.dry_run or options.rebuild):
        parser.exit(2, "--ui can only be used with --input and --output\n")
    return options


def main(arguments: list[str] | None = None) -> int:
    options = parse_arguments(arguments)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
    try:
        if options.check_recovery:
            return check_recovery(options.input or INPUT_FOLDER, options.output or OUTPUT_FOLDER)
        if options.retention_report is not None:
            folder = options.input or INPUT_FOLDER
            if not options.input:
                check_legacy_folders()
            check_storage(folder)
            total, due = archive_counts(folder, options.retention_report)
            print(f"Processed files: {total}. Modified at least {options.retention_report} days ago: {due}. No changes made.")
        elif options.ui:
            server.serve(options.input or INPUT_FOLDER, options.output or OUTPUT_FOLDER)
        elif options.sample:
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
        return report_error(exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
