"""Cash changes observed between accepted claim snapshots."""

import hashlib
from datetime import date
from decimal import Decimal
from typing import Any

from etl.diagnostics import BillingError

Row = dict[str, Any]
# Refunds reduce cash held. A downward refund correction therefore has a positive sign.
MOVEMENTS = (
    ("insurance_paid", "Insurer", "Payment", 1),
    ("patient_paid", "Patient", "Payment", 1),
    ("insurance_refund", "Insurer", "Refund", -1),
    ("patient_refund", "Patient", "Refund", -1),
)

PAYMENT_METHODS = (
    "Cash", "Check", "Credit Card", "Debit Card", "ACH", "EFT", "Wire Transfer", "Digital Wallet", "Other",
)
_METHOD_NAMES = {name.lower(): name for name in PAYMENT_METHODS}


class PaymentDetailError(BillingError):
    """A provider's transaction details cannot be applied to this claim."""

    def __init__(self, message: str, errors: list[str] | None = None) -> None:
        super().__init__(message)
        self.errors = errors if errors is not None else [message]


def normalize_method(details: Row) -> Row:
    """Canonicalize known methods without changing the provider's rejection evidence."""
    method = details.get("payment_method")
    if type(method) is str:
        name = _METHOD_NAMES.get(method.strip().lower())
        if name:
            return {**details, "payment_method": name}
    return details


def _detail_errors(entry: Row, label: str) -> list[str]:
    errors: list[str] = []
    method = entry.get("payment_method")
    if method is not None and (type(method) is not str or method not in PAYMENT_METHODS):
        errors.append(f"Invalid {label} method. Expected one of: {', '.join(PAYMENT_METHODS)}.")
    when = entry.get("transaction_date")
    if when is not None:
        parsed = None
        if type(when) is str:
            try:
                parsed = date.fromisoformat(when)
            except ValueError:
                parsed = None
        if parsed is None or parsed.isoformat() != when or parsed > date.today():
            errors.append(f"Invalid {label} date. Expected YYYY-MM-DD on or before today.")
    reference = entry.get("reference")
    if reference is not None and (
        type(reference) is not str or not reference.strip() or not reference.isprintable()
    ):
        errors.append(f"Invalid {label} reference. Expected nonblank printable text.")
    return errors


def _check_details(entry: Row, label: str) -> None:
    errors = _detail_errors(entry, label)
    if errors:
        raise PaymentDetailError(errors[0], errors)


def apply_details(history: list[Row], details: Row) -> list[Row]:
    """Attach details after computing deltas, so corrections never create cash movements."""
    updated = history.copy()
    errors: list[str] = []
    for field, payer, kind, _ in MOVEMENTS:
        if field not in details:
            continue
        values = normalize_method(details[field])
        label = f"{payer} {kind.lower()}"
        errors.extend(_detail_errors(values, label))
        for index in range(len(history) - 1, -1, -1):
            entry = history[index]
            if entry["payer"] == payer and entry["kind"] == kind:
                updated[index] = {**entry, **values}
                break
        else:
            errors.append(f"No matching transaction for {label} details.")
    if errors:
        raise PaymentDetailError(errors[0], errors)
    return updated


def _transaction_id(claim_id: str, entry: Row) -> str:
    cents = int(Decimal(str(entry["amount"])) * 100)
    fields = (
        claim_id, str(entry["record_version"]), entry["payer"], entry["kind"],
        str(cents), str(int(entry["opening_balance"])), entry["source_file"],
    )
    return "txn_" + hashlib.sha256("|".join(fields).encode("utf-8")).hexdigest()[:24]


def check_origin(row: Row) -> None:
    source, version = row.get("source_file"), row.get("record_version")
    if not isinstance(source, str) or not source or "\x00" in source:
        raise BillingError("Invalid source file for payment history.")
    if type(version) is not int or not 1 <= version <= 2**31 - 1:
        raise BillingError("Invalid claim version for payment history.")


def transactions(row: Row, previous: Row | None) -> list[Row]:
    check_origin(row)
    changes = []
    for field, payer, kind, sign in MOVEMENTS:
        before = Decimal(str(previous[field])) if previous else Decimal(0)
        amount = sign * (Decimal(str(row[field])) - before)
        if not amount:
            continue
        entry = {
            "record_version": row["record_version"],
            "payer": payer,
            "kind": kind,
            "amount": float(amount),
            "opening_balance": previous is None,
            "source_file": row["source_file"],
            "payment_method": None,
            "transaction_date": None,
            "reference": None,
        }
        entry["transaction_id"] = _transaction_id(row["internal_billing_id"], entry)
        changes.append(entry)
    return changes


def validate_history(row: Row, schema_version: str | None = None) -> None:
    """Replay each component separately so compensating errors cannot hide in net paid."""
    check_origin(row)
    history = row.get("payment_history")
    version = row["record_version"]
    invalid = BillingError("Invalid claim payment history. Check transaction IDs, versions and amounts.")
    if not isinstance(history, list):
        raise invalid
    totals = {field: Decimal(0) for field, *_ in MOVEMENTS}
    previous_version = 0
    for entry in history:
        if not isinstance(entry, dict):
            raise invalid
        if schema_version in ("3.3", "3.4") and "payment_method" in entry:
            raise invalid
        if schema_version in (None, "3.3", "3.4"):
            entry.setdefault("payment_method", None)
        has_details = "transaction_date" in entry or "reference" in entry
        if schema_version == "3.3" and has_details:
            raise invalid
        if not has_details and schema_version in (None, "3.3"):
            entry.update(transaction_date=None, reference=None)
        if entry.keys() != {
            "transaction_id", "record_version", "payer", "kind", "amount", "opening_balance", "source_file",
            "payment_method", "transaction_date", "reference",
        }:
            raise invalid
        check_origin(entry)
        _check_details(entry, "payment history")
        number, source, opening = entry["record_version"], entry["source_file"], entry["opening_balance"]
        amount = entry["amount"]
        if (
            number > version
            or type(opening) is not bool or (number == 1 and not opening)
            or type(amount) not in (int, float) or not 0 < abs(amount) < 10**10
            or round(amount, 2) != amount
        ):
            raise invalid
        if number != previous_version:
            if number < previous_version or (previous_version and opening):
                raise invalid
            if any(totals[p + "_refund"] > totals[p + "_paid"] for p in ("insurance", "patient")):
                raise invalid
            previous_version, version_source, version_opening = number, source, opening
            last_index = -1
        elif source != version_source or opening != version_opening:
            raise invalid

        for index, (field, payer, kind, sign) in enumerate(MOVEMENTS):
            if (entry["payer"], entry["kind"]) == (payer, kind):
                break
        else:
            raise invalid
        if index <= last_index or entry["transaction_id"] != _transaction_id(row["internal_billing_id"], entry):
            raise invalid
        last_index = index
        totals[field] += sign * Decimal(str(amount))
        if not 0 <= totals[field] < 10**10:
            raise invalid

    if any(value != Decimal(str(row[field])) for field, value in totals.items()):
        raise invalid
