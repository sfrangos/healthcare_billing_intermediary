from collections.abc import Iterable
from decimal import Decimal
from typing import Any

from etl.diagnostics import BillingError

ADJUSTMENT_FIELDS = ("adjustment_amount", "write_off_amount")
REFUND_FIELDS = ("insurance_refund", "patient_refund")
OPTIONAL_AMOUNTS = ADJUSTMENT_FIELDS + REFUND_FIELDS


def net_charge(row: dict[str, Any]) -> Decimal:
    return (
        Decimal(str(row["charge_amount"]))
        + Decimal(str(row.get("adjustment_amount", 0)))
        - Decimal(str(row.get("write_off_amount", 0)))
    )


def net_paid(row: dict[str, Any]) -> Decimal:
    return (
        Decimal(str(row["insurance_paid"])) + Decimal(str(row["patient_paid"]))
        - Decimal(str(row.get("insurance_refund", 0))) - Decimal(str(row.get("patient_refund", 0)))
    )


def credit(row: dict[str, Any]) -> Decimal:
    return max(net_paid(row) - net_charge(row), Decimal(0))


def _report_total(values: Iterable[Decimal]) -> float:
    total = sum(values, Decimal(0))
    number = float(total)
    if Decimal(str(number)) != total:
        raise BillingError("A billing total is too large to report without losing cents.")
    return number


def add_up(rows: Iterable[dict[str, Any]], *fields: str) -> float:
    return _report_total(Decimal(str(row.get(field, 0))) for row in rows for field in fields)


def net_total(rows: Iterable[dict[str, Any]]) -> float:
    return _report_total(net_charge(row) for row in rows)


def payer_net_total(rows: Iterable[dict[str, Any]], paid: str, refund: str) -> float:
    return _report_total(Decimal(str(row[paid])) - Decimal(str(row[refund])) for row in rows)


def payment_totals(rows: list[dict[str, Any]]) -> dict[str, float]:
    return {
        "paid": add_up(rows, "insurance_paid", "patient_paid"),
        "refunded": add_up(rows, *REFUND_FIELDS),
        "net_paid": _report_total(net_paid(row) for row in rows),
        "credits": _report_total(credit(row) for row in rows),
    }
