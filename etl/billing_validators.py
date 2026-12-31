import math
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any


# The statuses providers are known to send. Add new ones here, in lower case.
ALLOWED_STATUSES = {"pending", "complete"}

# CPT codes are four digits and a digit or letter. HCPCS codes are a letter and four digits.
CPT_FORMAT = re.compile(r"[0-9]{4}[0-9A-Z]|[A-Z][0-9]{4}")
ICD10_FORMAT = re.compile(r"[A-Z][0-9][0-9A-Z](\.?[0-9A-Z]{1,4})?")


def missing_id(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def usable_id(value: Any) -> bool:
    return not missing_id(value) and not isinstance(value, (bool, dict, list))


class ClaimRecordValidator:
    _TEXT_FIELDS = (
        "patient_id",
        "patient_name",
        "record_id",
        "claim_lifecycle_id",
        "claim_tracking_id",
        "provider_id",
        "provider_name",
        "insurance_provider",
        "department",
        "service_description",
    )
    _NUMERIC_FIELDS = (
        "charge_amount",
        "insurance_due",
        "patient_responsibility",
        "insurance_paid",
        "patient_paid",
        "remaining_balance",
    )
    _NON_NEGATIVE_FIELDS = (
        "charge_amount",
        "insurance_due",
        "patient_responsibility",
        "insurance_paid",
        "patient_paid",
    )
    _TOTALS_TOLERANCE = Decimal("0.01")

    def validate(self, row: dict[str, Any]) -> list[str]:
        errors: list[str] = []

        if missing_id(row.get("patient_id")):
            errors.append("Missing required patient identifier (patient_id/member_id).")

        source_schema = row.get("source_schema")
        if source_schema == "schema_rmg" and missing_id(row.get("claim_lifecycle_id")):
            errors.append("Missing required tracking ID: claim_lifecycle_id.")
        elif source_schema == "schema_svp" and missing_id(row.get("claim_tracking_id")):
            errors.append("Missing required tracking ID: claim_tracking_id.")

        for field in self._TEXT_FIELDS:
            if isinstance(row.get(field), (bool, dict, list)):
                errors.append(f"Invalid field type: {field} (expected text or a number).")

        if not self._is_valid_date(row.get("date_of_birth")):
            errors.append("Invalid date_of_birth format or impossible date (expected YYYY-MM-DD).")
        if not self._is_valid_date(row.get("service_date")):
            errors.append("Invalid service_date format or impossible date (expected YYYY-MM-DD).")
        else:
            # Valid dates are zero-padded text, so they compare in date order.
            if row["service_date"] > date.today().isoformat():
                errors.append("Impossible date: service_date is in the future.")
            if self._is_valid_date(row.get("date_of_birth")) and row["service_date"] < row["date_of_birth"]:
                errors.append("Impossible date: service_date is before date_of_birth.")

        for field, code_format in (("cpt_code", CPT_FORMAT), ("icd10_code", ICD10_FORMAT)):
            code = row.get(field)
            if not isinstance(code, str) or not code_format.fullmatch(code):
                errors.append(f"Missing or invalid code format: {field}.")

        for field in self._NUMERIC_FIELDS:
            amount = row.get(field)
            if not self._is_number(amount):
                errors.append(f"Invalid numeric field type: {field}.")
            elif abs(amount) >= 10**10 or round(amount, 2) != amount:
                errors.append(f"Invalid amount: {field} must fit 10 whole digits and at most two decimal places.")

        for field in self._NON_NEGATIVE_FIELDS:
            amount = row.get(field)
            if self._is_number(amount) and amount < 0:
                errors.append(f"Inconsistent financial value: {field} is negative.")

        insurance_due = row.get("insurance_due")
        insurance_paid = row.get("insurance_paid")
        if self._is_number(insurance_due) and self._is_number(insurance_paid) and insurance_paid > insurance_due:
            errors.append("Inconsistent financial value: insurance_paid exceeds insurance_due.")

        errors.extend(self._total_errors(row))

        status = str(row.get("payment_status")).lower()
        if status not in ALLOWED_STATUSES:
            errors.append(f"Unknown payment_status (expected one of: {', '.join(sorted(ALLOWED_STATUSES))}).")

        remaining_balance = row.get("remaining_balance")
        if status == "complete" and self._is_number(remaining_balance) and remaining_balance > 0:
            errors.append("Status/balance mismatch: payment_status is Complete while remaining_balance is positive.")

        return errors

    def _total_errors(self, row: dict[str, Any]) -> list[str]:
        if not all(self._is_number(row.get(field)) for field in self._NUMERIC_FIELDS):
            return []
        charge, insurance_due, patient_due, insurance_paid, patient_paid, balance = (
            Decimal(str(row[field])) for field in self._NUMERIC_FIELDS
        )

        errors: list[str] = []
        total_due = insurance_due + patient_due
        if self._differs(total_due, charge):
            errors.append(
                f"Totals do not add up: insurance_due plus patient_responsibility is {total_due:.2f}, "
                f"but charge_amount is {charge:.2f}."
            )
        expected_balance = charge - insurance_paid - patient_paid
        if self._differs(expected_balance, balance):
            errors.append(
                f"Totals do not add up: charge_amount minus payments is {expected_balance:.2f}, "
                f"but remaining_balance is {balance:.2f}."
            )
        return errors

    def _differs(self, first: Decimal, second: Decimal) -> bool:
        return abs(first - second) > self._TOTALS_TOLERANCE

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
