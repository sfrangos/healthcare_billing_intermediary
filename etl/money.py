import math
from collections.abc import Iterable
from typing import Any


def add_up(rows: Iterable[dict[str, Any]], *fields: str) -> float:
    """Add the fields of every row, rounded to the cent. fsum avoids a build-up of float error."""
    return round(math.fsum(row.get(field) or 0 for row in rows for field in fields), 2)
