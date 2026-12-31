import logging
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from etl.billing_validators import missing_id
from etl.json_files import read_consolidated, write_json
from etl.money import add_up, net_total
from etl.paths import CONSOLIDATED_NAME, OUTPUT_FOLDER, SUMMARY_NAME
from etl.run_files import run_report

logger = logging.getLogger(__name__)


def _totals(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "claims": len(rows),
        "charged": add_up(rows, "charge_amount"),
        "adjustments": add_up(rows, "adjustment_amount"),
        "write_offs": add_up(rows, "write_off_amount"),
        "net_charged": net_total(rows),
        "paid": add_up(rows, "insurance_paid", "patient_paid"),
        "remaining": add_up(rows, "remaining_balance"),
    }


def _group(rows: list[dict[str, Any]], key: str, *labels: str) -> list[dict[str, Any]]:
    """Total the rows for each value of key, with the most money owed first."""
    groups: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        value = row.get(key)
        if key == "provider_id" and missing_id(value):
            value = ("name", row.get("provider_name"))
        groups[value].append(row)
    totals = [
        {**{field: group[-1].get(field) for field in (key, *labels)}, **_totals(group)}
        for group in groups.values()
    ]
    return sorted(totals, key=lambda group: (-group["remaining"], str(group[key])))


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "totals": _totals(rows),
        "by_payer": _group(rows, "insurance_provider"),
        "by_provider": _group(rows, "provider_id", "provider_name"),
    }


def build_billing_summary(
    source: Path = OUTPUT_FOLDER / CONSOLIDATED_NAME,
    target: Path = OUTPUT_FOLDER / SUMMARY_NAME,
) -> Path:
    rows = read_consolidated(source)["consolidated_billing_entries"]
    write_json(
        target,
        {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "source_file": source.name,
            **summarize(rows),
        },
    )
    logger.info("Billing summary complete: %d claims", len(rows))
    return target


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(run_report(build_billing_summary))
