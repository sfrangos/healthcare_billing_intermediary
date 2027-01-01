import hashlib
import json
from collections import defaultdict
from typing import Any

from etl.billing_validators import payment_status, usable_id
from etl.money import OPTIONAL_AMOUNTS
from etl.payment_history import apply_details, check_origin, normalize_method, transactions

Row = dict[str, Any]
Key = tuple[str, ...]

# Derived fields and delivery metadata do not define a new claim version.
_LOAD_FIELDS = {
    "source_file", "load_order", "internal_billing_id", "record_version", "has_rejected_update", "payment_history",
}


def claim_key(row: Row) -> Key:
    """Return the key that every version of a claim shares: its claim ID, or its record if it has none."""
    for field in ("claim_lifecycle_id", "claim_tracking_id"):
        claim_id = row.get(field)
        if usable_id(claim_id):
            return (field, str(claim_id))
    return _record_key(row)


def _record_key(row: Row) -> Key:
    """Identify the provider's record. Providers may reuse these IDs, so a claim ID comes first."""
    return ("record", *(str(row.get(field)) for field in ("source_schema", "provider_id", "record_id")))


def internal_billing_id(row: Row) -> str:
    # A rejected record still needs an ID when its own identifiers contain broken Unicode.
    digest = hashlib.sha256("|".join(claim_key(row)).encode("utf-8", "surrogatepass")).hexdigest()[:20]
    return f"mbid_{digest}"


def _content(row: Row) -> Row:
    content = {field: value for field, value in row.items() if field not in _LOAD_FIELDS}
    for field in OPTIONAL_AMOUNTS:
        if type(content.get(field)) in (int, float) and content[field] == 0:
            del content[field]
    return content


def _different_provider(first: Row, second: Row) -> bool:
    a, b = first.get("provider_id"), second.get("provider_id")
    return usable_id(a) and usable_id(b) and str(a).strip().casefold() != str(b).strip().casefold()


def _has_record_id(row: Row) -> bool:
    return usable_id(row.get("provider_id")) and usable_id(row.get("record_id"))


class ClaimLedger:
    """The latest valid version of each claim, and the rejected records still to be corrected."""

    def __init__(self, claims: list[Row], rejected: list[Row]) -> None:
        self._claims: dict[Key, Row] = {}
        self._claims_by_record: defaultdict[Key, set[Key]] = defaultdict(set)
        self._rejected: dict[str, Row] = {}
        self._rejected_by_key: defaultdict[Key, set[str]] = defaultdict(set)
        # Rejections whose claim ID belongs to another provider, by their own provider record.
        self._collisions: defaultdict[Key, set[str]] = defaultdict(set)
        for row in claims:
            claim = {
                **row,
                "internal_billing_id": internal_billing_id(row),
                "record_version": row.get("record_version", 1),
                "has_rejected_update": row.get("has_rejected_update", False),
            }
            # Recompute legacy openings if the claim's billing ID was migrated.
            if row.get("internal_billing_id") != claim["internal_billing_id"]:
                claim["payment_history"] = transactions(claim, None)
            self._store(claim)
        for entry in rejected:
            if "internal_billing_id" in entry["record"]:
                entry["record"]["internal_billing_id"] = internal_billing_id(entry["record"])
            self.add_rejected(entry)

    @property
    def claims(self) -> list[Row]:
        return list(self._claims.values())

    @property
    def rejected(self) -> list[Row]:
        return list(self._rejected.values())

    def belongs_to_another_provider(self, row: Row) -> bool:
        """A claim ID is only unique within a provider, so a second provider cannot update the claim."""
        current = self._claims.get(claim_key(row))
        return current is not None and _different_provider(current, row)

    def add_valid(self, row: Row) -> str:
        """Store a claim version and return "new", "replaced" or "unchanged"."""
        row = row.copy()
        details = row.pop("payment_details", None)
        row["payment_status"] = payment_status(row["payment_status"])
        current = self._claims.get(claim_key(row))
        if current is None:
            outcome, version = "new", 1
        elif _content(current) == _content(row):
            outcome, version = "unchanged", current["record_version"]
        else:
            outcome, version = "replaced", current["record_version"] + 1

        accepted = {**row, "record_version": version, "has_rejected_update": False}
        history = current["payment_history"] if current else []
        if outcome != "unchanged":
            history = history + transactions(accepted, current)
        if details:
            updated = apply_details(history, details)
            if outcome == "unchanged" and updated != history:
                accepted["record_version"] += 1
                check_origin(accepted)
                outcome = "replaced"
            history = updated
        self._store({**accepted, "payment_history": history})
        self._clear_rejected(row, new=outcome == "new")
        return outcome

    def add_rejected(self, entry: Row, *, collision: bool = False, preserve_status_spelling: bool = False) -> None:
        """List a rejected record, and flag the claim it was meant to update unless another provider owns it."""
        row = entry["record"]
        key = claim_key(row)
        identity = _content(row)
        status = payment_status(row.get("payment_status"))
        if status and not preserve_status_spelling:
            identity["payment_status"] = status
        details = identity.get("payment_details")
        if isinstance(details, dict):
            identity["payment_details"] = {
                field: normalize_method(values) if isinstance(values, dict) else values
                for field, values in details.items()
            }
        content = json.dumps(identity, sort_keys=True)
        if content in self._rejected:
            return
        self._rejected[content] = entry
        if key[0] == "record":
            if not _has_record_id(row):
                return
            # A provider may reuse the record ID after this rejection. Keep the original match.
            if "matched_claim_id" in entry:
                if entry["matched_claim_id"] is None:
                    return
                field = "claim_tracking_id" if row["source_schema"] == "schema_svp" else "claim_lifecycle_id"
                key = (field, entry["matched_claim_id"])
            else:
                matches = self._claims_by_record.get(key, set())
                if len(matches) > 1:
                    entry["matched_claim_id"] = None
                    return
                if matches:
                    key = next(iter(matches))
                    entry["matched_claim_id"] = key[1]
        elif collision or "matched_claim_id" in entry:
            self._add_collision(content, entry)
            return
        self._rejected_by_key[key].add(content)
        if key in self._claims:
            self._claims[key]["has_rejected_update"] = True

    def _store(self, row: Row) -> None:
        key = claim_key(row)
        previous = self._claims.get(key)
        if previous and _has_record_id(previous):
            self._claims_by_record[_record_key(previous)].discard(key)
        self._claims[key] = row
        if _has_record_id(row):
            self._claims_by_record[_record_key(row)].add(key)

    def _add_collision(self, content: str, entry: Row) -> None:
        """Keep a rejection away from the other provider's claim, including after a reload."""
        entry["matched_claim_id"] = None
        if _has_record_id(entry["record"]):
            self._collisions[_record_key(entry["record"])].add(content)

    def _clear_rejected(self, row: Row, *, new: bool) -> None:
        keys = [claim_key(row)]
        record = _record_key(row)
        only_claim = _has_record_id(row) and len(self._claims_by_record[record]) == 1
        if only_claim:
            keys.append(record)
        for key in keys:
            for content in self._rejected_by_key.pop(key, ()):
                if _different_provider(self._rejected[content]["record"], row):
                    self._add_collision(content, self._rejected[content])
                else:
                    del self._rejected[content]
        # Resending an existing claim corrects nothing. A new claim ID for the same record and patient does.
        if new and only_claim:
            for content in list(self._collisions[record]):
                if self._rejected[content]["record"].get("patient_id") == row.get("patient_id"):
                    self._collisions[record].remove(content)
                    del self._rejected[content]
