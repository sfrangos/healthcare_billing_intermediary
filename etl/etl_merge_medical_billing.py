import logging
import shutil
from collections import Counter
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from etl.billing_normalizers import DEFAULT_NORMALIZER_REGISTRY
from etl.billing_validators import DEFAULT_RECORD_VALIDATOR, storable_text
from etl.claim_ledger import ClaimLedger, claim_key, internal_billing_id
from etl.diagnostics import BillingError, run_step
from etl.json_files import check_timestamp, read_consolidated, read_payload, write_json
from etl.paths import (
    CONSOLIDATED_NAME, ERROR_NAME, INPUT_FOLDER, OUTPUT_FOLDER, PATIENT_VIEW_NAME, SUMMARY_NAME,
    SAMPLE_BILLING_FILE, SAMPLE_INPUT_FOLDER, SAMPLE_OUTPUT_FOLDER, check_live_folders, check_storage,
    private_folder, require_regular_file,
)
from etl.payment_history import PaymentDetailError
from etl.run_files import lock_folder, publish, save_uploads
from etl.samples import SAMPLE_INPUT_NAMES

logger = logging.getLogger(__name__)


def default_input_files(input_folder: Path) -> list[str]:
    if not input_folder.is_dir():
        raise BillingError("Input folder not found")
    return sorted(
        path.name
        for path in input_folder.iterdir()
        if path.is_file() and path.suffix.lower() == ".json"
    )


def processed_path(source_path: Path) -> Path:
    """Return the archive name, numbered if a different file already has it."""
    path = source_path.with_name(f"{source_path.name}.processed")
    number = 1
    while True:
        require_regular_file(path)
        if not path.exists() or path.read_bytes() == source_path.read_bytes():
            return path
        path = source_path.with_name(f"{source_path.name}.{number}.processed")
        number += 1


def _mark_processed(source_paths: list[Path]) -> None:
    """Rename every file, or none, so a failed run can be repeated."""
    with ExitStack() as undo:
        for source in source_paths:
            archive = processed_path(source)
            if archive.exists():
                source.unlink()
                undo.callback(shutil.copy2, archive, source)
            else:
                source.replace(archive)
                undo.callback(archive.replace, source)
        undo.pop_all()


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


def read_ledger(folder: Path) -> ClaimLedger | None:
    if not any((folder / name).exists() for name in (CONSOLIDATED_NAME, ERROR_NAME, PATIENT_VIEW_NAME, SUMMARY_NAME)):
        return None
    try:
        if not (folder / CONSOLIDATED_NAME).exists() or not (folder / ERROR_NAME).exists():
            raise BillingError(f"both {CONSOLIDATED_NAME} and {ERROR_NAME} are required")
        data, errors = read_ledger_pair(folder)
        return ClaimLedger(data["consolidated_billing_entries"], errors["erroneous_records"])
    except (ValueError, RecursionError) as exc:
        reason = str(exc) if isinstance(exc, BillingError) else f"check {CONSOLIDATED_NAME} and {ERROR_NAME}"
        raise BillingError(
            f"Cannot add to the earlier results: {reason}. Restore the file, or use --rebuild to start over."
        ) from exc


def read_ledger_pair(folder: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    data = read_consolidated(folder / CONSOLIDATED_NAME)
    rejected_data = read_payload(folder / ERROR_NAME, "erroneous_records")
    check_timestamp(data)
    if data["generated_at_utc"] != rejected_data.get("generated_at_utc"):
        raise BillingError("the claims and rejections are from different runs")
    claims = data["consolidated_billing_entries"]
    rejected = rejected_data["erroneous_records"]
    count = rejected_data.get("total_erroneous_records")
    if type(count) is not int or count != len(rejected):
        raise BillingError(f"{ERROR_NAME} has an inconsistent record count")
    seen = set()
    for row in claims:
        key = claim_key(row)
        version = row.get("record_version", 1)
        if (
            key in seen or key[0] == "record"
            or type(version) is not int or version < 1
            or not isinstance(row.get("has_rejected_update", False), bool)
            or DEFAULT_RECORD_VALIDATOR.validate_details(row, saved=True)
        ):
            raise BillingError(f"{CONSOLIDATED_NAME} contains a duplicate or invalid claim")
        seen.add(key)
    for entry in rejected:
        reasons = entry.get("errors")
        record = entry.get("record")
        if (
            not isinstance(record, dict) or not isinstance(record.get("source_schema"), str)
            or not isinstance(entry.get("matched_claim_id"), (str, type(None)))
            or not isinstance(reasons, list) or not reasons
            or not all(isinstance(reason, str) for reason in reasons)
        ):
            raise BillingError(f"{ERROR_NAME} has an invalid rejection")
    return data, rejected_data


def build_consolidated(
    input_folder: Path = INPUT_FOLDER,
    output_folder: Path = OUTPUT_FOLDER,
    input_files: list[str] | None = None,
    *,
    rebuild: bool = False,
    keep_input: bool = False,
    dry_run: bool = False,
) -> Path:
    """Add input files to the ledger without building the two reports."""
    with staged_consolidation(
        input_folder, output_folder, input_files, rebuild=rebuild, keep_input=keep_input, dry_run=dry_run
    ):
        return output_folder / CONSOLIDATED_NAME


@contextmanager
def staged_consolidation(
    input_folder: Path,
    output_folder: Path,
    input_files: list[str] | None = None,
    *,
    rebuild: bool = False,
    keep_input: bool = False,
    dry_run: bool = False,
    uploads: dict[str, bytes] | None = None,
) -> Iterator[Path | None]:
    """Publish the ledger and any reports built by the caller as one batch."""
    sample = keep_input and uploads is None and (
        input_folder == SAMPLE_INPUT_FOLDER
        or (input_folder == SAMPLE_BILLING_FILE.parent and input_files == [SAMPLE_BILLING_FILE.name])
    )
    if sample and (
        input_folder.resolve() != input_folder
        or (output_folder == SAMPLE_OUTPUT_FOLDER and output_folder.resolve() != output_folder)
    ):
        raise BillingError("Sample folders must not be symbolic links.")
    sample_rebuild = (
        sample and rebuild and input_folder == SAMPLE_INPUT_FOLDER
        and output_folder == SAMPLE_OUTPUT_FOLDER
    )
    if not sample:
        check_live_folders(input_folder, output_folder)
    elif not sample_rebuild:
        if output_folder.resolve() in (input_folder, OUTPUT_FOLDER.resolve()):
            raise BillingError("Use a separate output folder for synthetic samples.")
        check_storage(output_folder)
    with ExitStack() as stack:
        if uploads is not None:
            if dry_run or keep_input or input_files is not None:
                raise BillingError("Uploads must be processed as a separate batch")
            private_folder(input_folder)
            input_files = sorted(uploads)
        if not input_folder.is_dir():
            raise BillingError("Input folder not found")
        if not dry_run:
            private_folder(output_folder)
            if not keep_input:
                stack.enter_context(lock_folder(input_folder))
            stack.enter_context(lock_folder(output_folder))

        files = default_input_files(input_folder) if input_files is None else input_files
        if sample and input_folder == SAMPLE_INPUT_FOLDER and set(files) != SAMPLE_INPUT_NAMES:
            raise BillingError("The sample input folder must contain exactly the bundled synthetic files.")
        if not files:
            raise BillingError("No JSON input files found")
        if any(Path(name).name != name or Path(name).suffix.lower() != ".json" for name in files):
            raise BillingError("Expected JSON file names in the input folder")
        if not all(map(storable_text, files)):
            raise BillingError("Input file names must be valid Unicode")
        if len(set(map(Path, files))) != len(files):
            raise BillingError("Each input file must be listed only once")
        if uploads is not None:
            stack.enter_context(save_uploads(input_folder, uploads))

        prior = None if rebuild else read_ledger(output_folder)
        stage = None
        if not dry_run:
            stage_parent = None if sample_rebuild else output_folder
            stage = Path(stack.enter_context(TemporaryDirectory(dir=stage_parent, prefix=".billing-stage-")))
        _consolidate(input_folder, files, prior or ClaimLedger([], []), stage, rebuild, keep_input)
        yield stage
        if stage is not None:
            if sample_rebuild:
                # Publish on the destination volume even when the system temp folder is on another drive.
                local = Path(stack.enter_context(TemporaryDirectory(dir=output_folder, prefix=".billing-stage-")))
                for report in stage.iterdir():
                    shutil.copy2(report, local)
                stage = local
            with publish(stage, output_folder):
                if not keep_input:
                    _mark_processed([input_folder / filename for filename in files])


def _consolidate(
    input_folder: Path, files: list[str], ledger: ClaimLedger, stage: Path | None, rebuild: bool, keep_input: bool
) -> None:
    carried_over = len(ledger.claims)
    logger.info("Processing %d input file(s), %d claims carried over", len(files), carried_over)

    input_stats: list[dict[str, Any]] = []
    totals: Counter[str] = Counter()
    for load_order, filename in enumerate(files, start=1):
        source_path = input_folder / filename
        require_regular_file(source_path)
        if not source_path.exists():
            raise FileNotFoundError(f"Input file not found: {source_path}")

        counts: Counter[str] = Counter()
        for normalized_row in DEFAULT_NORMALIZER_REGISTRY.normalize_file_rows(source_path, load_order):
            row = _enrich_row(normalized_row)
            errors = DEFAULT_RECORD_VALIDATOR.validate(row)
            conflict = ledger.belongs_to_another_provider(row)
            if conflict:
                errors.append("Claim ID is already used by another provider.")
            if not errors:
                try:
                    counts[ledger.add_valid(row)] += 1
                except PaymentDetailError as exc:
                    errors.extend(exc.errors)
            if errors:
                entry = _error_entry(row, errors)
                if conflict:
                    entry["matched_claim_id"] = None
                ledger.add_rejected(entry)
                counts["erroneous"] += 1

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
                "processed_file": None if keep_input else processed_path(source_path).name,
            }
        )
        logger.info("Input %d: %d valid, %d erroneous", load_order, valid, counts["erroneous"])

    flagged = sum(row["has_rejected_update"] for row in ledger.claims)
    if stage is not None:
        generated_at = datetime.now(timezone.utc).isoformat()
        write_json(
            stage / ERROR_NAME,
            {
                "generated_at_utc": generated_at,
                "source_folder": input_folder.name,
                "total_erroneous_records": len(ledger.rejected),
                "erroneous_records": ledger.rejected,
            },
        )
        write_json(
            stage / CONSOLIDATED_NAME,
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
                    "total_transactions": sum(len(row["payment_history"]) for row in ledger.claims),
                    "target_schema_version": "3.5",
                },
                "consolidated_billing_entries": ledger.claims,
            },
        )

    logger.info(
        "%s: %d consolidated, %d erroneous, %d replaced, %d with a rejected update",
        "Dry run, nothing was changed" if stage is None else "Claims checked",
        len(ledger.claims), len(ledger.rejected), totals["replaced"], flagged,
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(run_step(build_consolidated))
