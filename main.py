import argparse
import logging
import sys
from pathlib import Path

from etl.paths import INPUT_FOLDER, OUTPUT_FOLDER, SAMPLE_INPUT_FOLDER, SAMPLE_OUTPUT_FOLDER
from etl.pipeline import run_pipeline
from ui import server


def parse_arguments(arguments: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Combine medical billing files into one list of claims, a patient view and a summary."
    )
    parser.add_argument("--input", type=Path, help=f"folder with the .json files to read (default: {INPUT_FOLDER.name})")
    parser.add_argument("--output", type=Path, help=f"folder for the results (default: {OUTPUT_FOLDER.name})")
    parser.add_argument("--rebuild", action="store_true", help="ignore earlier results and start over")
    parser.add_argument("--dry-run", action="store_true", help="show the counts without changing any file")
    parser.add_argument("--sample", action="store_true", help="run on the made-up claims in sample_data")
    parser.add_argument("--ui", action="store_true", help="open a page in your browser to add files and see the results")
    options = parser.parse_args(arguments)
    if options.sample and (options.input or options.output):
        parser.error("--sample cannot be used with --input or --output")
    if options.ui and (options.sample or options.dry_run or options.rebuild):
        parser.error("--ui can only be used with --input and --output")
    return options


def main(arguments: list[str] | None = None) -> int:
    options = parse_arguments(arguments)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
    try:
        if options.ui:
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
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
