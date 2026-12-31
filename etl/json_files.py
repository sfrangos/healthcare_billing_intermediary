import json
import math
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from etl.paths import check_storage, private_folder, require_regular_file


def unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON field")
    return result


def _finite_number(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("non-finite report number")
    return value


def read_payload(path: Path, key: str) -> dict[str, Any]:
    require_regular_file(path)
    try:
        payload = json.loads(
            path.read_text(encoding="utf-8"), object_pairs_hook=unique_fields,
            parse_constant=_finite_number, parse_float=_finite_number,
        )
    except ValueError as exc:
        raise ValueError(f"{path.name} is not valid JSON: {exc}") from exc
    rows = payload.get(key) if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"{path.name} has no valid list of {key}")
    return payload


def read_rows(path: Path, key: str) -> list[dict[str, Any]]:
    return read_payload(path, key)[key]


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
