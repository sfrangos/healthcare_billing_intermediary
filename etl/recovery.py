"""Read-only checks for the last published billing batch."""

import re
import stat
from datetime import datetime, timedelta
from os.path import normcase
from pathlib import Path
from typing import Any

from etl.billing_validators import payment_status
from etl.build_billing_summary import summarize
from etl.build_patient_claims_view import patient_view
from etl.claim_ledger import ClaimLedger, internal_billing_id
from etl.diagnostics import BillingError
from etl.etl_merge_medical_billing import read_ledger_pair
from etl.json_files import read_payload
from etl.paths import CONSOLIDATED_NAME, PATIENT_VIEW_NAME, SUMMARY_NAME, check_live_folders
from etl.retention import ARCHIVE

REPORT_ERRORS = (OSError, ValueError, KeyError, TypeError, RecursionError, OverflowError)


def _snapshot(folder: Path) -> dict[str, tuple[int, ...]]:
    entries = {}
    for path in folder.iterdir():
        info = path.lstat()
        entries[path.name] = (
            info.st_mode, info.st_nlink, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
        )
    return entries


def _check_timestamp(report: dict[str, Any]) -> None:
    if datetime.fromisoformat(report["generated_at_utc"]).utcoffset() != timedelta(0):
        raise ValueError("Expected UTC timestamp")


def _same_json(actual: Any, expected: Any) -> bool:
    # Python equality alone accepts true in place of a count of one.
    if type(actual) is not type(expected):
        return False
    if isinstance(actual, dict):
        return actual.keys() == expected.keys() and all(_same_json(actual[k], expected[k]) for k in actual)
    if isinstance(actual, list):
        return len(actual) == len(expected) and all(_same_json(a, b) for a, b in zip(actual, expected))
    return actual == expected


def _check_counts(data: dict[str, Any], *fields: str) -> None:
    if any(type(data[field]) is not int or data[field] < 0 for field in fields):
        raise ValueError("Invalid record count")


def _expected_archives(summary: dict[str, Any]) -> set[str]:
    sequence = summary["input_file_sequence"]
    stats = summary["input_stats"]
    if not isinstance(sequence, list) or not sequence or not isinstance(stats, list) or len(stats) != len(sequence):
        raise ValueError("Incomplete input history")
    _check_counts(
        summary, "claims_carried_over", "total_records_loaded", "replacements_applied",
        "erroneous_records_filtered", "claims_with_rejected_update",
    )
    archives = set()
    loaded = summary["claims_carried_over"]
    if not isinstance(summary["rebuilt"], bool) or (summary["rebuilt"] and loaded):
        raise ValueError("Invalid initial claim count")
    replaced = rejected = 0
    for position, (source, entry) in enumerate(zip(sequence, stats), 1):
        _check_counts(
            entry, "load_order", "records_read", "records_valid", "records_erroneous", "records_after_file",
            "new_from_file", "replaced_from_file", "unchanged_from_file",
        )
        loaded += entry["new_from_file"]
        replaced += entry["replaced_from_file"]
        rejected += entry["records_erroneous"]
        valid = entry["new_from_file"] + entry["replaced_from_file"] + entry["unchanged_from_file"]
        if (
            entry["records_read"] != entry["records_valid"] + entry["records_erroneous"]
            or entry["records_valid"] != valid
            or entry["records_after_file"] != loaded
        ):
            raise ValueError("Inconsistent input counts")
        archive = entry["processed_file"]
        if (
            entry["source_file"] != source or entry["load_order"] != position
            or not isinstance(source, str) or Path(source).name != source or Path(source).suffix.lower() != ".json"
            or not isinstance(archive, str) or not archive.startswith(source)
            or not re.fullmatch(r"(?:\.[1-9][0-9]*)?\.processed", archive[len(source):])
        ):
            raise ValueError("Invalid archive reference")
        archives.add(normcase(archive))
    if (
        len(set(map(normcase, sequence))) != len(sequence) or loaded != summary["total_records_loaded"]
        or replaced != summary["replacements_applied"] or rejected != summary["erroneous_records_filtered"]
    ):
        raise ValueError("Inconsistent batch summary")
    return archives


def _check_rejections(errors: dict[str, Any]) -> None:
    _check_counts(errors, "total_erroneous_records")
    fields = ("source_file", "source_schema", "record_id", "claim_lifecycle_id", "claim_tracking_id")
    for entry in errors["erroneous_records"]:
        row = entry["record"]
        if (
            any(not _same_json(row[field], entry[field]) for field in fields)
            or row["source_schema"] not in ("schema_rmg", "schema_svp")
            or not isinstance(row["source_file"], str) or not row["source_file"]
            or row["internal_billing_id"] != internal_billing_id(row)
        ):
            raise ValueError("Inconsistent rejection")


def _remove_report_fields(report: dict[str, Any], totals: tuple[str, ...], fields: tuple[str, ...]) -> None:
    """Compare older reports using only the columns their schema included."""
    if "patients" in report:
        for patient in report["patients"]:
            for field in totals:
                del patient[f"total_{field}"]
            for claim in patient["claims"]:
                for field in fields:
                    del claim[field]
    else:
        for group in [report["totals"], *report["by_payer"], *report["by_provider"]]:
            for field in totals:
                del group[field]


def _remove_transaction_fields(report: dict[str, Any], *fields: str) -> None:
    for patient in report["patients"]:
        for claim in patient["claims"]:
            for entry in claim["payment_history"]:
                for field in fields:
                    del entry[field]


def _check_reports(output: Path, archives: set[str]) -> list[str]:
    try:
        data, errors = read_ledger_pair(output)
        _check_timestamp(data)
        summary = data["etl_summary"]
        _check_rejections(errors)
        # Recompute rejection flags so a saved flag cannot conceal a missing rejection.
        rows = [dict(row, has_rejected_update=False) for row in data["consolidated_billing_entries"]]
        ledger = ClaimLedger(rows, [])
        # Earlier runs counted rejected status spellings separately.
        for entry in errors["erroneous_records"]:
            ledger.add_rejected(entry, preserve_status_spelling=True)
        claims = ledger.claims
        if (
            errors["total_erroneous_records"] != len(ledger.rejected)
            or summary["claims_with_rejected_update"] != sum(row["has_rejected_update"] for row in claims)
            or claims != data["consolidated_billing_entries"]
        ):
            raise ValueError("Inconsistent ledger")
        expected = _expected_archives(summary)
    except REPORT_ERRORS:
        return ["Claims, rejections or batch metadata are missing, unreadable or inconsistent. Verify the ledger pair."]

    problems = []
    # Compare directory entries only. Never open a path supplied by a report.
    missing = expected - archives
    if missing:
        problems.append(f"Missing or unsafe archives from the last batch: {len(missing)}. Reconcile inputs before retrying.")

    for name, key, build, label in (
        (PATIENT_VIEW_NAME, "patients", patient_view, "Patient view"),
        (SUMMARY_NAME, "by_provider", summarize, "Billing summary"),
    ):
        try:
            report = read_payload(output / name, key)
            _check_timestamp(report)
            del report["generated_at_utc"]
            if name == PATIENT_VIEW_NAME:
                # Earlier reports retained the provider's capitalization.
                for patient in report["patients"]:
                    for claim in patient["claims"]:
                        claim["claim_status"] = payment_status(claim["claim_status"])
            expected_report = {"source_file": CONSOLIDATED_NAME, **build(claims)}
            matches = _same_json(report, expected_report)
            version = summary.get("target_schema_version")
            if not matches and version in ("3.0", "3.1", "3.2", "3.3", "3.4") and name == PATIENT_VIEW_NAME:
                _remove_transaction_fields(expected_report, "payment_method")
                matches = _same_json(report, expected_report)
            if not matches and version in ("3.0", "3.1", "3.2", "3.3") and name == PATIENT_VIEW_NAME:
                _remove_transaction_fields(expected_report, "transaction_date", "reference")
                matches = _same_json(report, expected_report)
            if not matches and version in ("3.0", "3.1", "3.2") and name == PATIENT_VIEW_NAME:
                _remove_report_fields(expected_report, (), ("payment_history",))
                matches = _same_json(report, expected_report)
            if not matches and version in ("3.0", "3.1"):
                _remove_report_fields(
                    expected_report, ("refunded", "net_paid", "credits"),
                    ("insurance_refund", "patient_refund", "net_paid", "credit"),
                )
                matches = _same_json(report, expected_report)
            if not matches and version == "3.0":
                _remove_report_fields(
                    expected_report, ("write_offs", "adjustments", "net_charged"),
                    ("write_off_amount", "adjustment_amount", "net_charge"),
                )
                matches = _same_json(report, expected_report)
        except REPORT_ERRORS:
            matches = False
        if not matches:
            problems.append(f"{label} is missing, unreadable or inconsistent. Verify the ledger before regenerating it.")
    return problems


def check_recovery(input_folder: Path, output_folder: Path) -> int:
    try:
        check_live_folders(input_folder, output_folder)
    except RuntimeError as exc:
        raise BillingError("Cannot resolve billing folders. Check for circular links.") from exc
    inputs = _snapshot(input_folder)
    outputs = _snapshot(output_folder)
    names = [name.casefold() for folder in (inputs, outputs) for name in folder]
    locks = names.count(".billing-lock")
    stages = sum(name.startswith(".billing-stage-") for name in names)
    backups = sum(name.startswith(".billing-backup-") for name in names)
    temporary = sum(name.endswith(".json.tmp") for name in names)
    archives = set()
    pending = unsafe = 0
    for name, (mode, links, _, size, *_) in inputs.items():
        archive = ARCHIVE.fullmatch(name)
        if not archive and not name.lower().endswith(".json"):
            continue
        if not stat.S_ISREG(mode) or links != 1 or (archive and size == 0):
            unsafe += 1
        elif archive:
            archives.add(normcase(name))
        else:
            pending += 1

    print(f"Pending inputs: {pending}. Processed archives: {len(archives)}. Unsafe entries: {unsafe}.")
    print(f"Locks: {locks}. Staging: {stages}. Backups: {backups}. Temporary files: {temporary}.")
    problems = []
    if locks:
        problems.append("A writer may be active. Confirm all writers have stopped before reviewing locks.")
    if stages or backups or temporary:
        problems.append("Preserve staging, backups and temporary files for recovery review.")
    if unsafe:
        problems.append("Check for empty archives and linked or non-regular billing files.")
    problems.extend(_check_reports(output_folder, archives))
    if inputs != _snapshot(input_folder) or outputs != _snapshot(output_folder):
        problems.append("Folders changed during inspection. Stop writers and repeat the check.")

    if problems:
        for problem in problems:
            print(problem)
        print("Recovery review required. Preserve the files and follow the recovery steps in README.md.")
        return 1
    print("Recovery check passed. Reports are consistent and the last batch's archives are present.")
    return 0
