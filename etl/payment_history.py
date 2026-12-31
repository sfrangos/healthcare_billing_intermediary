"""Cash changes observed between accepted claim snapshots."""

import hashlib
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


def _transaction_id(claim_id: str, entry: Row) -> str:
    cents = int(Decimal(str(entry["amount"])) * 100)
    fields = (
        claim_id, str(entry["record_version"]), entry["payer"], entry["kind"],
        str(cents), str(int(entry["opening_balance"])), entry["source_file"],
    )
    return "txn_" + hashlib.sha256("|".join(fields).encode("utf-8")).hexdigest()[:24]


def _check_origin(row: Row) -> None:
    source, version = row.get("source_file"), row.get("record_version")
    if not isinstance(source, str) or not source or "\x00" in source:
        raise BillingError("Invalid source file for payment history.")
    if type(version) is not int or not 1 <= version <= 2**31 - 1:
        raise BillingError("Invalid claim version for payment history.")


def transactions(row: Row, previous: Row | None) -> list[Row]:
    _check_origin(row)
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
        }
        entry["transaction_id"] = _transaction_id(row["internal_billing_id"], entry)
        changes.append(entry)
    return changes


def validate_history(row: Row) -> None:
    """Replay each component separately so compensating errors cannot hide in net paid."""
    _check_origin(row)
    history = row.get("payment_history")
    version = row["record_version"]
    invalid = BillingError("Invalid claim payment history. Check transaction IDs, versions and amounts.")
    if not isinstance(history, list):
        raise invalid
    totals = {field: Decimal(0) for field, *_ in MOVEMENTS}
    previous_version = 0
    for entry in history:
        if not isinstance(entry, dict) or entry.keys() != {
            "transaction_id", "record_version", "payer", "kind", "amount", "opening_balance", "source_file",
        }:
            raise invalid
        _check_origin(entry)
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
