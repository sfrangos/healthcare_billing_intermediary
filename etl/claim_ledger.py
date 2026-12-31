import hashlib
import json
from collections import defaultdict
from typing import Any

Row = dict[str, Any]
Key = tuple[str, ...]

# Fields that say how a claim was loaded, not what the claim is.
_LOAD_FIELDS = {"source_file", "load_order", "internal_billing_id", "record_version", "has_rejected_update"}


def claim_key(row: Row) -> Key:
    """Return the key that every version of a claim shares."""
    for field in ("claim_lifecycle_id", "claim_tracking_id"):
        if row.get(field):
            return (field, str(row[field]))
    return ("fallback", *(str(row.get(field)) for field in ("source_schema", "provider_id", "record_id")))


def internal_billing_id(row: Row) -> str:
    digest = hashlib.sha256("|".join(claim_key(row)).encode("utf-8")).hexdigest()[:20]
    return f"mbid_{digest}"


def _record_key(row: Row) -> Key | None:
    """Identify the provider's record, for rejected records that have no claim ID."""
    if not row.get("record_id"):
        return None
    return ("record", *(str(row.get(field)) for field in ("source_schema", "provider_id", "record_id")))


def _content(row: Row) -> str:
    return json.dumps({field: value for field, value in row.items() if field not in _LOAD_FIELDS}, sort_keys=True)


def _keys(row: Row) -> set[Key]:
    return {key for key in (claim_key(row), _record_key(row)) if key}


class ClaimLedger:
    """The latest valid version of each claim, and the rejected records still to be corrected."""

    def __init__(self, claims: list[Row], rejected: list[Row]) -> None:
        self._claims: dict[Key, Row] = {}
        self._claim_by_record: dict[Key, Key] = {}
        self._rejected: dict[str, Row] = {}
        self._rejected_by_key: defaultdict[Key, set[str]] = defaultdict(set)
        for entry in rejected:
            self._store_rejected(entry)
        for row in claims:
            self._store(
                {
                    **row,
                    "internal_billing_id": internal_billing_id(row),
                    "record_version": row.get("record_version", 1),
                    "has_rejected_update": row.get("has_rejected_update", False),
                }
            )

    @property
    def claims(self) -> list[Row]:
        return list(self._claims.values())

    @property
    def rejected(self) -> list[Row]:
        return list(self._rejected.values())

    def add_valid(self, row: Row) -> str:
        """Store a claim version and return "new", "replaced" or "unchanged"."""
        current = self._claims.get(claim_key(row))
        if current is None:
            outcome, version = "new", 1
        elif _content(current) == _content(row):
            outcome, version = "unchanged", current["record_version"]
        else:
            outcome, version = "replaced", current["record_version"] + 1

        self._store({**row, "record_version": version, "has_rejected_update": False})
        self._clear_rejected(row)
        return outcome

    def add_rejected(self, entry: Row) -> None:
        """List a rejected record, and flag the claim it was meant to update."""
        record = entry["record"]
        self._store_rejected(entry)

        key = claim_key(record)
        if key not in self._claims:
            key = self._claim_by_record.get(_record_key(record) or key, key)
        if key in self._claims:
            self._claims[key]["has_rejected_update"] = True

    def _store(self, row: Row) -> None:
        # A replaced claim keeps its place in the output.
        self._claims[claim_key(row)] = row
        record_key = _record_key(row)
        if record_key:
            self._claim_by_record[record_key] = claim_key(row)

    def _store_rejected(self, entry: Row) -> None:
        content = _content(entry["record"])
        self._rejected.setdefault(content, entry)
        for key in _keys(entry["record"]):
            self._rejected_by_key[key].add(content)

    def _clear_rejected(self, row: Row) -> None:
        for key in _keys(row):
            for content in self._rejected_by_key.pop(key, ()):
                self._rejected.pop(content, None)
