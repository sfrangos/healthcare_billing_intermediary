import math
from datetime import datetime
from typing import Any


class ClaimRecordValidator:
    _IDENTITY_FIELDS = ("patient_id", "patient_name", "record_id", "claim_lifecycle_id", "claim_tracking_id")
    _NUMERIC_FIELDS = (
        "charge_amount",
        "insurance_due",
        "patient_responsibility",
        "insurance_paid",
        "patient_paid",
        "remaining_balance",
    )
    _NON_NEGATIVE_FIELDS = ("charge_amount", "insurance_due", "patient_responsibility")

    def validate(self, row: dict[str, Any]) -> list[str]:
        errors: list[str] = []

        if not row.get("patient_id"):
            errors.append("Missing required patient identifier (patient_id/member_id).")

        source_schema = row.get("source_schema")
        if source_schema == "schema_rmg" and not row.get("claim_lifecycle_id"):
            errors.append("Missing required tracking ID: claim_lifecycle_id.")
        elif source_schema == "schema_svp" and not row.get("claim_tracking_id"):
            errors.append("Missing required tracking ID: claim_tracking_id.")

        for field in self._IDENTITY_FIELDS:
            if isinstance(row.get(field), (dict, list)):
                errors.append(f"Invalid field type: {field} (expected text or a number).")

        if not self._is_valid_date(row.get("date_of_birth")):
            errors.append("Invalid date_of_birth format or impossible date (expected YYYY-MM-DD).")
        if not self._is_valid_date(row.get("service_date")):
            errors.append("Invalid service_date format or impossible date (expected YYYY-MM-DD).")

        for field in self._NUMERIC_FIELDS:
            if not self._is_number(row.get(field)):
                errors.append(f"Invalid numeric field type: {field}.")

        for field in self._NON_NEGATIVE_FIELDS:
            amount = row.get(field)
            if self._is_number(amount) and amount < 0:
                errors.append(f"Inconsistent financial value: {field} is negative.")

        insurance_due = row.get("insurance_due")
        insurance_paid = row.get("insurance_paid")
        if self._is_number(insurance_due) and self._is_number(insurance_paid) and insurance_paid > insurance_due:
            errors.append("Inconsistent financial value: insurance_paid exceeds insurance_due.")

        remaining_balance = row.get("remaining_balance")
        if row.get("payment_status") == "Complete" and self._is_number(remaining_balance) and remaining_balance > 0:
            errors.append("Status/balance mismatch: payment_status is Complete while remaining_balance is positive.")

        return errors

    @staticmethod
    def _is_number(value: Any) -> bool:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        try:
            return math.isfinite(value)
        except OverflowError:
            return False

    @staticmethod
    def _is_valid_date(value: Any) -> bool:
        if not isinstance(value, str):
            return False
        try:
            # strptime also accepts 2026-1-3, so compare with the padded form.
            return datetime.strptime(value, "%Y-%m-%d").date().isoformat() == value
        except ValueError:
            return False


DEFAULT_RECORD_VALIDATOR = ClaimRecordValidator()
