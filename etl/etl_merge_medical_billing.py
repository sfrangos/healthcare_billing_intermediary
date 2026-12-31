import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from etl.billing_normalizers import DEFAULT_NORMALIZER_REGISTRY
from etl.billing_validators import DEFAULT_RECORD_VALIDATOR
from etl.paths import CONSOLIDATED_FILE, ERROR_FILE, INPUT_FOLDER

logger = logging.getLogger(__name__)


def _default_input_files(input_folder: Path | None = None) -> list[str]:
    folder = input_folder or INPUT_FOLDER
    return sorted(
        path.name
        for path in folder.iterdir()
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
    """Rename every file, or none: a partly marked set would lose claims on the next run."""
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


def _source_id_field_name(source_schema: str) -> str:
    if source_schema == "schema_svp":
        return "claim_entry_id"
    return "entry_id"


def _compute_internal_billing_id(row: dict[str, Any]) -> str:
    native_id = row.get("record_id") or row.get("claim_lifecycle_id") or row.get("claim_tracking_id")
    key_parts = (
        str(row.get("source_schema") or ""),
        str(row.get("provider_id") or ""),
        str(native_id or ""),
    )
    digest = hashlib.sha256("|".join(key_parts).encode("utf-8")).hexdigest()[:20]
    return f"mbid_{digest}"


def _enrich_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        **row,
        "source_native_id_field": _source_id_field_name(row["source_schema"]),
        "source_native_id": row.get("record_id"),
        "internal_billing_id": _compute_internal_billing_id(row),
        "record_version": 1,
    }


def _lifecycle_dedupe_key(row: dict[str, Any]) -> tuple[Any, ...]:
    if row.get("claim_lifecycle_id"):
        return ("claim_lifecycle_id", row["claim_lifecycle_id"])
    if row.get("claim_tracking_id"):
        return ("claim_tracking_id", row["claim_tracking_id"])
    return ("fallback", row.get("source_schema"), row.get("provider_id"), row.get("record_id"))


def _split_by_validity(
    rows: list[dict[str, Any]], filename: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return the valid rows and an error entry for each invalid one."""
    valid_rows: list[dict[str, Any]] = []
    error_entries: list[dict[str, Any]] = []
    for row in rows:
        errors = DEFAULT_RECORD_VALIDATOR.validate(row)
        if not errors:
            valid_rows.append(row)
            continue
        error_entries.append(
            {
                "source_file": filename,
                "source_schema": row.get("source_schema"),
                "record_id": row.get("record_id"),
                "claim_lifecycle_id": row.get("claim_lifecycle_id"),
                "claim_tracking_id": row.get("claim_tracking_id"),
                "errors": errors,
                "record": row,
            }
        )
    return valid_rows, error_entries


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def build_fresh_consolidated(
    input_files: list[str] | None = None,
    output_path: Path | None = None,
    error_output_path: Path | None = None,
) -> Path:
    files = _default_input_files() if input_files is None else input_files
    if not files:
        raise ValueError(f"No JSON input files found in: {INPUT_FOLDER}")
    target = output_path or CONSOLIDATED_FILE
    error_target = error_output_path or ERROR_FILE

    logger.info("Processing %d input file(s)", len(files))

    # A replaced claim keeps the position where its key was first seen.
    claims_by_key: dict[tuple[Any, ...], dict[str, Any]] = {}
    input_stats: list[dict[str, Any]] = []
    erroneous_entries: list[dict[str, Any]] = []
    replacements = 0

    for load_order, filename in enumerate(files, start=1):
        source_path = INPUT_FOLDER / filename
        if not source_path.exists():
            raise FileNotFoundError(f"Input file not found: {source_path}")

        rows = [
            _enrich_row(row)
            for row in DEFAULT_NORMALIZER_REGISTRY.normalize_file_rows(source_path, load_order)
        ]
        valid_rows, file_errors = _split_by_validity(rows, filename)
        erroneous_entries.extend(file_errors)

        count_before_file = len(claims_by_key)
        for row in valid_rows:
            claims_by_key[_lifecycle_dedupe_key(row)] = row
        new_claims = len(claims_by_key) - count_before_file
        replaced_claims = len(valid_rows) - new_claims
        replacements += replaced_claims

        input_stats.append(
            {
                "load_order": load_order,
                "source_file": filename,
                "records_read": len(rows),
                "records_valid": len(valid_rows),
                "records_erroneous": len(file_errors),
                "records_after_file": len(claims_by_key),
                "new_from_file": new_claims,
                "replaced_from_file": replaced_claims,
                "processed_file": _processed_path(source_path).name,
            }
        )
        logger.info(
            "Processed %s: %d valid, %d erroneous",
            filename, len(valid_rows), len(file_errors),
        )

    consolidated_rows = list(claims_by_key.values())
    _write_json(
        target,
        {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "etl_summary": {
                "loaded_sequentially": True,
                "input_file_sequence": files,
                "input_stats": input_stats,
                "dedupe_rule": "latest file wins by claim_lifecycle_id or claim_tracking_id",
                "total_records_loaded": len(consolidated_rows),
                "replacements_applied": replacements,
                "erroneous_records_filtered": len(erroneous_entries),
                "target_schema_version": "2.0",
            },
            "consolidated_billing_entries": consolidated_rows,
        },
    )
    _write_json(
        error_target,
        {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "source_folder": INPUT_FOLDER.name,
            "total_erroneous_records": len(erroneous_entries),
            "erroneous_records": erroneous_entries,
        },
    )

    # Mark inputs only once their claims are saved, so a failed run can be repeated.
    _mark_processed([INPUT_FOLDER / filename for filename in files])

    logger.info(
        "ETL complete: %d consolidated, %d erroneous, %d dedup replacements",
        len(consolidated_rows), len(erroneous_entries), replacements,
    )
    return target


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    out = build_fresh_consolidated()
    print(f"ETL complete. Wrote consolidated output to: {out}")
