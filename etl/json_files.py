import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from etl.paths import SAMPLE_OUTPUT_FOLDER, check_storage, private_folder


def read_payload(path: Path, key: str) -> dict[str, Any]:
    if path.is_symlink():
        raise ValueError("Billing results cannot be symbolic links.")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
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
    if path.parent.parent != SAMPLE_OUTPUT_FOLDER or not path.parent.name.startswith(".billing-stage-"):
        check_storage(path.parent)
    private_folder(path.parent)
    file = NamedTemporaryFile(dir=path.parent, suffix=".json.tmp", mode="w", encoding="utf-8", delete=False)
    temporary = Path(file.name)
    try:
        with file:
            json.dump(payload, file, indent=2, allow_nan=False)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
