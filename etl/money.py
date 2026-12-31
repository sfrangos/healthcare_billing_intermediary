from collections.abc import Iterable
from decimal import Decimal
from typing import Any

from etl.diagnostics import BillingError


def net_charge(row: dict[str, Any]) -> Decimal:
    return (
        Decimal(str(row["charge_amount"]))
        + Decimal(str(row.get("adjustment_amount", 0)))
        - Decimal(str(row.get("write_off_amount", 0)))
    )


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
