import json
import math
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from etl.billing_validators import DEFAULT_RECORD_VALIDATOR, payment_status
from etl.claim_ledger import internal_billing_id
from etl.diagnostics import BillingError
from etl.money import ADJUSTMENT_FIELDS, OPTIONAL_AMOUNTS
from etl.paths import check_storage, private_folder, require_regular_file
from etl.payment_history import transactions, validate_history


def unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON field")
    return result


def exact_float(token: str) -> float:
    value = float(token)
    try:
        if math.isfinite(value) and Decimal(str(value)) == Decimal(token):
            return 0.0 if value == 0 else value
    except InvalidOperation as exc:
        raise ValueError("Invalid decimal number") from exc
    raise ValueError("Number cannot be represented without loss")


def read_payload(path: Path, key: str) -> dict[str, Any]:
    require_regular_file(path)
    try:
        payload = json.loads(
            path.read_text(encoding="utf-8"), object_pairs_hook=unique_fields,
            parse_constant=exact_float, parse_float=exact_float,
        )
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"{path.name} is not valid JSON: {exc}") from exc
    rows = payload.get(key) if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"{path.name} has no valid list of {key}")
    return payload


def check_timestamp(report: dict[str, Any]) -> None:
    stamp = report.get("generated_at_utc")
    if not isinstance(stamp, str) or datetime.fromisoformat(stamp).utcoffset() != timedelta(0):
        raise ValueError("Expected UTC timestamp")


def read_consolidated(path: Path) -> dict[str, Any]:
    data = read_payload(path, "consolidated_billing_entries")
    summary = data.get("etl_summary", {})
    if not isinstance(summary, dict):
        raise ValueError("Invalid batch metadata")
    version = summary.get("target_schema_version")
    required = {
        "3.0": (), "3.1": ADJUSTMENT_FIELDS,
        "3.2": OPTIONAL_AMOUNTS, "3.3": OPTIONAL_AMOUNTS, "3.4": OPTIONAL_AMOUNTS, "3.5": OPTIONAL_AMOUNTS,
    }
    has_history = version in ("3.3", "3.4", "3.5")
    batch = "etl_summary" in data or "generated_at_utc" in data
    if batch and (not isinstance(version, str) or version not in required):
        raise ValueError("Unsupported consolidated schema version")
    count = 0
    seen = set()
    for row in data["consolidated_billing_entries"]:
        for field in OPTIONAL_AMOUNTS:
            if version is not None and (field in row) != (field in required[version]):
                raise ValueError("Financial amounts do not match the consolidated schema")
            row.setdefault(field, 0)
        if DEFAULT_RECORD_VALIDATOR.validate_amounts(row):
            raise BillingError(
                "Invalid claim amounts. Check payment_status, net charge, split, payments, refunds and remaining_balance."
            )
        if version in ("3.0", "3.1") and row["insurance_paid"] > row["insurance_due"]:
            raise BillingError("Invalid insurer payment in legacy consolidated file.")
        row["payment_status"] = payment_status(row["payment_status"])
        if batch and ("payment_history" in row) != has_history:
            raise BillingError("Payment history does not match the consolidated schema.")
        if not batch and "payment_history" not in row:
            row.setdefault("record_version", 1)
            row.setdefault("source_file", path.name)
        claim_id = row.get("internal_billing_id")
        if batch or "payment_history" in row or "internal_billing_id" in row:
            if not isinstance(claim_id, str) or not claim_id:
                raise BillingError("Invalid claim identity for payment history.")
            if claim_id in seen:
                raise BillingError("Duplicate claim in consolidated file.")
            seen.add(claim_id)
        if "payment_history" in row:
            if claim_id != internal_billing_id(row):
                raise BillingError("Invalid claim identity for payment history.")
            validate_history(row, version)
        else:
            # Older snapshots expose only a cumulative opening position.
            opening = row if claim_id else {**row, "internal_billing_id": internal_billing_id(row)}
            row["payment_history"] = transactions(opening, None)
        count += len(row["payment_history"])
    if batch:
        loaded = summary.get("total_records_loaded")
        if type(loaded) is not int or loaded != len(data["consolidated_billing_entries"]):
            raise BillingError("Inconsistent claim record count.")
    expected = summary.get("total_transactions")
    if has_history and (type(expected) is not int or expected != count):
        raise BillingError("Inconsistent payment history count.")
    if not has_history and "total_transactions" in summary:
        raise BillingError("Unexpected payment history count in legacy batch.")
    return data


def write_json(path: Path, payload: dict[str, Any]) -> None:
    """Write to a temporary file first, so a failed write leaves the old file intact."""
    check_storage(path.parent)
    require_regular_file(path)
    private_folder(path.parent)
    file = NamedTemporaryFile(dir=path.parent, suffix=".json.tmp", mode="w", encoding="utf-8", delete=False)
    temporary = Path(file.name)
    try:
        with file:
            json.dump(payload, file, indent=2, allow_nan=False)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
