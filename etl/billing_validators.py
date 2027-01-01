import math
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from etl.money import OPTIONAL_AMOUNTS, REFUND_FIELDS, net_charge, net_paid


PAYMENT_STATUSES = ("Pending", "Complete", "Unpaid", "Partially Paid", "Paid", "Written Off", "Overpaid")
ALLOWED_STATUSES = {status.lower(): status for status in PAYMENT_STATUSES}

# CPT codes are four digits and a digit or letter. HCPCS codes are a letter and four digits.
CPT_FORMAT = re.compile(r"[0-9]{4}[0-9A-Z]|[A-Z][0-9]{4}")
ICD10_FORMAT = re.compile(r"[A-Z][0-9][0-9A-Z](\.?[0-9A-Z]{1,4})?")
UNSTORABLE = re.compile("[\x00\ud800-\udfff]")


def payment_status(value: object) -> str | None:
    return ALLOWED_STATUSES.get(value.strip().lower()) if type(value) is str else None


def storable_text(value: str) -> bool:
    """JSON can escape NUL and unpaired surrogates, which UTF-8 files or PostgreSQL cannot store."""
    return not UNSTORABLE.search(value)


def _is_valid_text_or_number(value: Any) -> bool:
    if type(value) is str:
        return storable_text(value)
    if type(value) is int:
        return True
    if type(value) is float:
        return math.isfinite(value)
    return False


def missing_id(value: Any) -> bool:
    return value is None or (type(value) is str and not value.strip())


def usable_id(value: Any) -> bool:
    # Rejected number tokens are a str subclass. Saving makes them plain text, so both must give the same key.
    return not missing_id(value) and _is_valid_text_or_number(str(value) if isinstance(value, str) else value)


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
    _METADATA_FIELDS = ("provider_type", "provider_address", "provider_phone")
    _NUMERIC_FIELDS = (
        *OPTIONAL_AMOUNTS,
        "charge_amount",
        "insurance_due",
        "patient_responsibility",
        "insurance_paid",
        "patient_paid",
        "remaining_balance",
    )
    _NON_NEGATIVE_FIELDS = (
        *REFUND_FIELDS,
        "write_off_amount",
        "charge_amount",
        "insurance_due",
        "patient_responsibility",
        "insurance_paid",
        "patient_paid",
    )
    _TOTALS_TOLERANCE = Decimal("0.01")

    def validate(self, row: dict[str, Any]) -> list[str]:
        return self.validate_details(row) + self.validate_amounts(row)

    def validate_details(self, row: dict[str, Any], *, saved: bool = False) -> list[str]:
        """Check everything but amounts. Saved claims keep text and metadata that earlier versions accepted."""
        errors: list[str] = []

        if missing_id(row.get("patient_id")):
            errors.append("Missing required patient identifier (patient_id/member_id).")

        source_schema = row.get("source_schema")
        if source_schema == "schema_rmg" and missing_id(row.get("claim_lifecycle_id")):
            errors.append("Missing required tracking ID: claim_lifecycle_id.")
        elif source_schema == "schema_svp" and missing_id(row.get("claim_tracking_id")):
            errors.append("Missing required tracking ID: claim_tracking_id.")

        for field in self._TEXT_FIELDS if saved else self._TEXT_FIELDS + self._METADATA_FIELDS:
            value = row.get(field)
            if value is None or (saved and type(value) is str):
                continue
            if not _is_valid_text_or_number(value):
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
            if type(code) is not str or not code_format.fullmatch(code):
                errors.append(f"Missing or invalid code format: {field}.")

        return errors

    def validate_amounts(self, row: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        amounts = {}
        for field in self._NUMERIC_FIELDS:
            amount = row.get(field, 0) if field in OPTIONAL_AMOUNTS else row.get(field)
            if not self._is_number(amount):
                errors.append(f"Invalid numeric field type: {field}.")
            elif abs(amount) >= 10**10 or round(amount, 2) != amount:
                errors.append(f"Invalid amount: {field} must fit 10 whole digits and at most two decimal places.")
            else:
                amounts[field] = Decimal(str(amount))

        for field in self._NON_NEGATIVE_FIELDS:
            if field in amounts and amounts[field] < 0:
                errors.append(f"Inconsistent financial value: {field} is negative.")

        status = payment_status(row.get("payment_status"))
        if status is None:
            errors.append(f"Unknown payment_status (expected one of: {', '.join(PAYMENT_STATUSES)}).")
        if status == "Complete" and amounts.get("remaining_balance", 0) > 0:
            errors.append("Status/balance mismatch: payment_status is Complete while remaining_balance is positive.")

        if len(amounts) != len(self._NUMERIC_FIELDS):
            return errors

        net = net_charge(row)
        if net < 0:
            errors.append("Inconsistent financial value: net charge is negative.")
        total_due = amounts["insurance_due"] + amounts["patient_responsibility"]
        if self._differs(total_due, net):
            errors.append(
                f"Totals do not add up: insurance_due plus patient_responsibility is {total_due:.2f}, "
                f"but the net charge is {net:.2f}."
            )
        for refund, payment, due in (
            ("insurance_refund", "insurance_paid", "insurance_due"),
            ("patient_refund", "patient_paid", "patient_responsibility"),
        ):
            if amounts[refund] > max(0, amounts[payment] - amounts[due]):
                errors.append(f"Inconsistent financial value: {refund} exceeds the payer's overpayment.")

        paid = net_paid(row)
        refunded = amounts["insurance_refund"] + amounts["patient_refund"]
        if refunded > 0 and paid < net:
            errors.append("Combined refunds exceed the claim credit.")
        expected_balance = net - paid
        balance = amounts["remaining_balance"]
        if self._differs(expected_balance, balance) or (refunded > 0 and expected_balance != balance):
            errors.append(
                f"Totals do not add up: net charge minus payments after refunds is {expected_balance:.2f}, "
                f"but remaining_balance is {balance:.2f}."
            )
        # A tolerated one-cent discrepancy must not turn a debt into a settlement or a credit.
        if status == "Unpaid" and not (paid == 0 and net > 0 and balance > 0):
            errors.append("Unpaid requires no payments and a positive balance.")
        elif status == "Partially Paid" and not (0 < paid < net and balance > 0):
            errors.append("Partially Paid requires a payment below the net charge and a positive balance.")
        elif status == "Paid" and not (paid == net and paid > 0 and balance == 0):
            errors.append("Paid requires payments covering a positive net charge and a zero balance.")
        elif status == "Written Off" and not (amounts["write_off_amount"] > 0 and paid == net and balance == 0):
            errors.append("Written Off requires a positive write-off, a settled net charge and a zero balance.")
        elif status == "Overpaid" and not (paid > net and balance < 0):
            errors.append("Overpaid requires payments above the net charge and a credit balance.")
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
        if type(value) is not str:
            return False
        try:
            # strptime also accepts 2026-1-3, so compare with the padded form.
            return datetime.strptime(value, "%Y-%m-%d").date().isoformat() == value
        except ValueError:
            return False


DEFAULT_RECORD_VALIDATOR = ClaimRecordValidator()
