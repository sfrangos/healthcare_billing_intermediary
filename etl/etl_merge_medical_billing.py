import logging
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from etl.billing_normalizers import DEFAULT_NORMALIZER_REGISTRY
from etl.billing_validators import DEFAULT_RECORD_VALIDATOR
from etl.claim_ledger import ClaimLedger, internal_billing_id
from etl.json_files import read_rows, write_json
from etl.paths import CONSOLIDATED_NAME, ERROR_NAME, INPUT_FOLDER, OUTPUT_FOLDER

logger = logging.getLogger(__name__)


def default_input_files(input_folder: Path) -> list[str]:
    if not input_folder.is_dir():
        raise ValueError(f"Input folder not found: {input_folder}")
    return sorted(
        path.name
        for path in input_folder.iterdir()
        if path.is_file() and path.suffix.lower() == ".json"
    )


def _processed_path(source_path: Path) -> Path:
    """Return the archive name, numbered if a different file already has it."""
    path = source_path.with_name(f"{source_path.name}.processed")
    number = 1
    while path.exists() and path.read_bytes() != source_path.read_bytes():
        path = source_path.with_name(f"{source_path.name}.{number}.processed")
        number += 1
    return path


def _mark_processed(source_paths: list[Path]) -> None:
    """Rename every file, or none, so a failed run can be repeated."""
    renamed: list[tuple[Path, Path]] = []
    try:
        for source_path in source_paths:
            processed_path = _processed_path(source_path)
            source_path.replace(processed_path)
            renamed.append((source_path, processed_path))
    except OSError:
        for source_path, processed_path in renamed:
            processed_path.replace(source_path)
        raise


def _enrich_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        **row,
        "source_native_id_field": "claim_entry_id" if row["source_schema"] == "schema_svp" else "entry_id",
        "source_native_id": row.get("record_id"),
        "internal_billing_id": internal_billing_id(row),
    }


def _error_entry(row: dict[str, Any], errors: list[str]) -> dict[str, Any]:
    fields = ("source_file", "source_schema", "record_id", "claim_lifecycle_id", "claim_tracking_id")
    return {**{field: row.get(field) for field in fields}, "errors": errors, "record": row}


def _load_ledger(consolidated_path: Path, error_path: Path) -> ClaimLedger:
    try:
        claims = read_rows(consolidated_path, "consolidated_billing_entries") if consolidated_path.exists() else []
        rejected = read_rows(error_path, "erroneous_records") if error_path.exists() else []
        if not all(isinstance(entry.get("record"), dict) for entry in rejected):
            raise ValueError(f"{error_path.name} has an entry without its record")
    except ValueError as exc:
        raise ValueError(
            f"Cannot add to the earlier results: {exc}. Restore the file, or use --rebuild to start over."
        ) from exc
    return ClaimLedger(claims, rejected)


def build_consolidated(
    input_folder: Path = INPUT_FOLDER,
    output_folder: Path = OUTPUT_FOLDER,
    input_files: list[str] | None = None,
    *,
    rebuild: bool = False,
    keep_input: bool = False,
    dry_run: bool = False,
) -> Path:
    """Add input files to the consolidated claims and return the consolidated file's path.

    rebuild ignores the earlier results, keep_input leaves the input files in place,
    and dry_run only logs the counts.
    """
    if input_folder.resolve() == output_folder.resolve():
        raise ValueError("Input and output must be different folders")
    files = default_input_files(input_folder) if input_files is None else input_files
    if not files:
        raise ValueError(f"No JSON input files found in: {input_folder}")

    consolidated_path = output_folder / CONSOLIDATED_NAME
    error_path = output_folder / ERROR_NAME
    ledger = ClaimLedger([], []) if rebuild else _load_ledger(consolidated_path, error_path)
    carried_over = len(ledger.claims)
    logger.info("Processing %d input file(s), %d claims carried over", len(files), carried_over)

    input_stats: list[dict[str, Any]] = []
    totals: Counter[str] = Counter()
    for load_order, filename in enumerate(files, start=1):
        source_path = input_folder / filename
        if not source_path.exists():
            raise FileNotFoundError(f"Input file not found: {source_path}")

        counts: Counter[str] = Counter()
        for normalized_row in DEFAULT_NORMALIZER_REGISTRY.normalize_file_rows(source_path, load_order):
            row = _enrich_row(normalized_row)
            errors = DEFAULT_RECORD_VALIDATOR.validate(row)
            if errors:
                ledger.add_rejected(_error_entry(row, errors))
                counts["erroneous"] += 1
            else:
                counts[ledger.add_valid(row)] += 1

        totals += counts
        valid = counts["new"] + counts["replaced"] + counts["unchanged"]
        input_stats.append(
            {
                "load_order": load_order,
                "source_file": filename,
                "records_read": valid + counts["erroneous"],
                "records_valid": valid,
                "records_erroneous": counts["erroneous"],
                "records_after_file": len(ledger.claims),
                "new_from_file": counts["new"],
                "replaced_from_file": counts["replaced"],
                "unchanged_from_file": counts["unchanged"],
                "processed_file": None if keep_input else _processed_path(source_path).name,
            }
        )
        logger.info("Read %s: %d valid, %d erroneous", filename, valid, counts["erroneous"])

    flagged = sum(row["has_rejected_update"] for row in ledger.claims)
    if not dry_run:
        generated_at = datetime.now(timezone.utc).isoformat()
        write_json(
            error_path,
            {
                "generated_at_utc": generated_at,
                "source_folder": input_folder.name,
                "total_erroneous_records": len(ledger.rejected),
                "erroneous_records": ledger.rejected,
            },
        )
        write_json(
            consolidated_path,
            {
                "generated_at_utc": generated_at,
                "etl_summary": {
                    "rebuilt": rebuild,
                    "input_file_sequence": files,
                    "input_stats": input_stats,
                    "dedupe_rule": "latest file wins by claim_lifecycle_id or claim_tracking_id",
                    "claims_carried_over": carried_over,
                    "total_records_loaded": len(ledger.claims),
                    "replacements_applied": totals["replaced"],
                    "erroneous_records_filtered": totals["erroneous"],
                    "claims_with_rejected_update": flagged,
                    "target_schema_version": "3.0",
                },
                "consolidated_billing_entries": ledger.claims,
            },
        )
        # Mark inputs only once their claims are saved, so a failed run can be repeated.
        if not keep_input:
            _mark_processed([input_folder / filename for filename in files])

    logger.info(
        "%s: %d consolidated, %d erroneous, %d replaced, %d with a rejected update",
        "Dry run, nothing was changed" if dry_run else "ETL complete",
        len(ledger.claims), len(ledger.rejected), totals["replaced"], flagged,
    )
    return consolidated_path


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    build_consolidated()
