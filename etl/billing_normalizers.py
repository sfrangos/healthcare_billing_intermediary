import json
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from etl.diagnostics import BillingError, InputFileError
from etl.json_files import exact_float, unique_fields
from etl.samples import read_input


# Accepted fields hold plain values. Reports of deeper rejected values could exceed the JSON writer's limit.
MAX_DEPTH = 50


class _InvalidNumber(str):
    """Keep a rejected numeric token as evidence without accepting it as a text reference."""


def _payment_details(entry: dict[str, Any], insurer: str, patient: str) -> dict[str, Any]:
    details = {}
    for field, prefix in (
        ("insurance_paid", f"{insurer}_payment"), ("patient_paid", f"{patient}_payment"),
        ("insurance_refund", f"{insurer}_refund"), ("patient_refund", f"{patient}_refund"),
    ):
        values = {}
        if entry.get(f"{prefix}_date") is not None:
            values["transaction_date"] = entry[f"{prefix}_date"]
        if entry.get(f"{prefix}_reference") is not None:
            values["reference"] = entry[f"{prefix}_reference"]
        if entry.get(f"{prefix}_method") is not None:
            values["payment_method"] = entry[f"{prefix}_method"]
        if values:
            details[field] = values
    return {"payment_details": details} if details else {}


def _parse_float(token: str) -> float | str:
    try:
        return exact_float(token)
    except ValueError:
        # Keep the original token in the rejected record.
        return _InvalidNumber(token)


def _too_deep(value: Any) -> bool:
    level = [value]
    for _ in range(MAX_DEPTH):
        level = [
            child for item in level if isinstance(item, (dict, list))
            for child in (item.values() if isinstance(item, dict) else item)
        ]
        if not level:
            return False
    return True


class BaseClaimNormalizer(ABC):
    source_schema: str
    entries_key: str
    provider_key: str

    def can_handle(self, data: dict[str, Any]) -> bool:
        return self.entries_key in data

    @abstractmethod
    def normalize_rows(self, data: dict[str, Any], source_file: str, load_order: int) -> list[dict[str, Any]]:
        raise NotImplementedError


class SchemaRmgNormalizer(BaseClaimNormalizer):
    source_schema = "schema_rmg"
    entries_key = "billing_entries"
    provider_key = "provider"

    def normalize_rows(self, data: dict[str, Any], source_file: str, load_order: int) -> list[dict[str, Any]]:
        provider = data.get(self.provider_key, {})
        rows: list[dict[str, Any]] = []
        for entry in data[self.entries_key]:
            rows.append(
                {
                    "source_file": source_file,
                    "source_schema": self.source_schema,
                    "load_order": load_order,
                    "provider_id": provider.get("provider_id"),
                    "provider_name": provider.get("name"),
                    "provider_type": provider.get("type"),
                    "provider_address": provider.get("address"),
                    "provider_phone": provider.get("phone"),
                    "record_id": entry.get("entry_id"),
                    "claim_lifecycle_id": entry.get("claim_lifecycle_id"),
                    "claim_tracking_id": None,
                    "patient_id": entry.get("patient_id"),
                    "patient_name": entry.get("patient_name"),
                    "date_of_birth": entry.get("date_of_birth"),
                    "service_date": entry.get("service_date"),
                    "department": entry.get("department"),
                    "service_description": entry.get("service_description"),
                    "cpt_code": entry.get("cpt_code"),
                    "icd10_code": entry.get("icd10_code"),
                    "insurance_provider": entry.get("insurance_provider"),
                    "charge_amount": entry.get("charge_amount"),
                    "adjustment_amount": entry.get("adjustment_amount", 0),
                    "write_off_amount": entry.get("write_off_amount", 0),
                    "insurance_due": entry.get("insurance_due"),
                    "patient_responsibility": entry.get("patient_responsibility"),
                    "insurance_paid": entry.get("insurance_paid"),
                    "patient_paid": entry.get("patient_paid"),
                    "insurance_refund": entry.get("insurance_refund", 0),
                    "patient_refund": entry.get("patient_refund", 0),
                    "remaining_balance": entry.get("remaining_balance"),
                    "payment_status": entry.get("payment_status"),
                    **_payment_details(entry, "insurance", "patient"),
                }
            )
        return rows


class SchemaSvpNormalizer(BaseClaimNormalizer):
    source_schema = "schema_svp"
    entries_key = "claims_payload"
    provider_key = "provider_profile"

    def normalize_rows(self, data: dict[str, Any], source_file: str, load_order: int) -> list[dict[str, Any]]:
        provider = data.get(self.provider_key, {})
        rows: list[dict[str, Any]] = []
        for entry in data[self.entries_key]:
            rows.append(
                {
                    "source_file": source_file,
                    "source_schema": self.source_schema,
                    "load_order": load_order,
                    "provider_id": provider.get("provider_uid"),
                    "provider_name": provider.get("medical_group_name"),
                    "provider_type": provider.get("facility_type"),
                    "provider_address": provider.get("mailing_address"),
                    "provider_phone": provider.get("contact_number"),
                    "record_id": entry.get("claim_entry_id"),
                    "claim_lifecycle_id": None,
                    "claim_tracking_id": entry.get("claim_tracking_id"),
                    "patient_id": entry.get("member_id"),
                    "patient_name": entry.get("member_full_name"),
                    "date_of_birth": entry.get("dob"),
                    "service_date": entry.get("visit_on"),
                    "department": entry.get("clinic_area"),
                    "service_description": entry.get("service_item_desc"),
                    "cpt_code": entry.get("proc_code_cpt"),
                    "icd10_code": entry.get("dx_code_icd10"),
                    "insurance_provider": entry.get("payer_name"),
                    "charge_amount": entry.get("billed_amt"),
                    "adjustment_amount": entry.get("adjustment_amt", 0),
                    "write_off_amount": entry.get("write_off_amt", 0),
                    "insurance_due": entry.get("insurer_due_amt"),
                    "patient_responsibility": entry.get("member_due_amt"),
                    "insurance_paid": entry.get("insurer_paid_amt"),
                    "patient_paid": entry.get("member_paid_amt"),
                    "insurance_refund": entry.get("insurer_refund_amt", 0),
                    "patient_refund": entry.get("member_refund_amt", 0),
                    "remaining_balance": entry.get("open_balance_amt"),
                    "payment_status": entry.get("claim_state"),
                    **_payment_details(entry, "insurer", "member"),
                }
            )
        return rows


class ClaimNormalizerRegistry:
    def __init__(self, normalizers: list[BaseClaimNormalizer]) -> None:
        self.normalizers = normalizers

    def normalize_file_rows(self, source_path: Path, load_order: int) -> list[dict[str, Any]]:
        try:
            data = json.loads(
                read_input(source_path),
                parse_constant=_InvalidNumber, parse_float=_parse_float, object_pairs_hook=unique_fields,
            )
        except BillingError:
            raise
        except (ValueError, RecursionError) as exc:
            raise InputFileError("Malformed JSON", source_path.name, load_order) from exc
        matches = [n for n in self.normalizers if n.can_handle(data)] if isinstance(data, dict) else []
        if not matches:
            raise InputFileError("Unsupported schema", source_path.name, load_order)
        if len(matches) > 1:
            raise InputFileError("Multiple schemas", source_path.name, load_order)
        normalizer = matches[0]
        entries = data[normalizer.entries_key]
        provider = data.get(normalizer.provider_key, {})
        if not isinstance(provider, dict) or not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
            raise InputFileError("Unexpected structure", source_path.name, load_order)
        rows = normalizer.normalize_rows(data, source_path.name, load_order)
        if any(map(_too_deep, rows)):
            raise InputFileError("Unexpected structure", source_path.name, load_order)
        return rows


DEFAULT_NORMALIZER_REGISTRY = ClaimNormalizerRegistry(
    normalizers=[SchemaRmgNormalizer(), SchemaSvpNormalizer()]
)
