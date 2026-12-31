import json
from pathlib import Path
from typing import Any


def read_rows(path: Path, key: str) -> list[dict[str, Any]]:
    """Return the list of objects stored under key in one of the pipeline's own files."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"{path.name} is not valid JSON: {exc}") from exc
    rows = payload.get(key) if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"{path.name} has no valid list of {key}")
    return rows


def write_json(path: Path, payload: dict[str, Any]) -> None:
    """Write to a temporary file first, so a failed write leaves the old file intact."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.tmp")
    try:
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
