from datetime import date, timedelta
from pathlib import Path

import pytest

from etl.billing_validators import DEFAULT_RECORD_VALIDATOR
from tests.helpers import sample_row


def test_validator_accepts_valid_row() -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate(sample_row())
    assert errors == [], f"Expected no errors, got: {errors}"


def test_validator_rejects_missing_id_and_bad_date() -> None:
    row = sample_row()
    row["patient_id"] = None
    row["date_of_birth"] = "04/31/1989"
    errors = DEFAULT_RECORD_VALIDATOR.validate(row)
    assert any("patient identifier" in err for err in errors), errors
    assert any("date_of_birth" in err for err in errors), errors


def test_validator_rejects_numeric_type_mismatch() -> None:
    row = sample_row()
    row["charge_amount"] = "not-a-number"
    errors = DEFAULT_RECORD_VALIDATOR.validate(row)
    assert any("charge_amount" in err for err in errors), errors


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("service_date", "2026-1-3"),
        ("claim_lifecycle_id", ["CLM-1"]),
        ("patient_id", {"id": 1}),
        ("patient_name", ["James"]),
        ("charge_amount", 10**400),
    ],
)
def test_validator_rejects_malformed_value(field: str, value: object) -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), field: value})
    assert any(field in err for err in errors), errors


def test_validator_rejects_split_that_does_not_match_charge() -> None:
    row = {**sample_row(), "insurance_due": 260.0, "patient_responsibility": 40.0}
    errors = DEFAULT_RECORD_VALIDATOR.validate(row)
    assert len(errors) == 1, errors
    assert "300.00" in errors[0] and "175.00" in errors[0]


def test_validator_rejects_balance_that_does_not_match_payments() -> None:
    row = {**sample_row(), "insurance_paid": 100.0, "patient_paid": 25.0, "remaining_balance": 60.0}
    errors = DEFAULT_RECORD_VALIDATOR.validate(row)
    assert len(errors) == 1, errors
    assert "50.00" in errors[0] and "60.00" in errors[0]


@pytest.mark.parametrize("field", ["insurance_paid", "patient_paid"])
def test_validator_rejects_negative_payment(field: str) -> None:
    row = {**sample_row(), field: -5.0, "remaining_balance": 180.0}
    errors = DEFAULT_RECORD_VALIDATOR.validate(row)
    assert errors == [f"Inconsistent financial value: {field} is negative."]


@pytest.mark.parametrize(
    ("charge", "accepted"), [(175.0, True), (175.01, True), (174.99, True), (175.02, False), (174.98, False)]
)
def test_totals_may_differ_by_one_cent(charge: float, accepted: bool) -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), "charge_amount": charge})
    assert (errors == []) is accepted, errors


def test_totals_are_not_compared_when_an_amount_is_not_a_number() -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), "charge_amount": "175"})
    assert errors == ["Invalid numeric field type: charge_amount."]


@pytest.mark.parametrize("status", ["Pending", "pending", "COMPLETE"])
def test_status_ignores_case(status: str) -> None:
    row = {**sample_row(), "payment_status": status, "patient_paid": 45.0, "insurance_paid": 130.0, "remaining_balance": 0.0}
    assert DEFAULT_RECORD_VALIDATOR.validate(row) == []


@pytest.mark.parametrize("status", [None, "", "Compleet", 1])
def test_unknown_status_is_rejected(status: object) -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), "payment_status": status})
    assert len(errors) == 1 and "payment_status" in errors[0], errors


def test_lower_case_complete_still_needs_a_zero_balance() -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), "payment_status": "complete"})
    assert any("Status/balance mismatch" in err for err in errors), errors


@pytest.mark.parametrize(
    ("field", "value", "accepted"),
    [
        ("cpt_code", "99213", True),
        ("cpt_code", "0001F", True),
        ("cpt_code", "J1100", True),
        ("cpt_code", "nonsense", False),
        ("cpt_code", "9921", False),
        ("cpt_code", None, False),
        ("cpt_code", 99213, False),
        ("icd10_code", "I10", True),
        ("icd10_code", "E78.5", True),
        ("icd10_code", "E785", True),
        ("icd10_code", "S52.521A", True),
        ("icd10_code", "Z3A.20", True),
        ("icd10_code", "10", False),
        ("icd10_code", "E78.", False),
        ("icd10_code", None, False),
    ],
)
def test_code_formats(field: str, value: object, accepted: bool) -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), field: value})
    assert (errors == []) is accepted, errors


def test_service_date_must_not_be_in_the_future() -> None:
    today, tomorrow = date.today(), date.today() + timedelta(days=1)
    assert DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), "service_date": today.isoformat()}) == []
    errors = DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), "service_date": tomorrow.isoformat()})
    assert len(errors) == 1 and "future" in errors[0], errors


def test_service_date_must_not_be_before_birth() -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), "service_date": "1984-03-11"})
    assert len(errors) == 1 and "before date_of_birth" in errors[0], errors
    assert DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), "service_date": "1984-03-12"}) == []


@pytest.mark.parametrize(
    "field", ["patient_id", "record_id", "provider_id", "provider_name", "insurance_provider", "department", "service_description"]
)
@pytest.mark.parametrize("value", [{"name": "Aetna"}, ["Aetna"]])
def test_text_fields_must_not_hold_objects_or_lists(field: str, value: object) -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), field: value})
    assert errors == [f"Invalid field type: {field} (expected text or a number)."]


@pytest.mark.parametrize("field", ["patient_id", "claim_lifecycle_id"])
@pytest.mark.parametrize("value", [True, False, "  "])
def test_required_identifiers_cannot_be_boolean_or_blank(field: str, value: object) -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), field: value})
    assert len(errors) == 1 and field in errors[0]


@pytest.mark.parametrize("amount", [175.001, 10**10, 1e308])
def test_amounts_must_fit_database_precision(amount: float) -> None:
    row = {**sample_row(), "charge_amount": amount, "insurance_due": amount,
           "patient_responsibility": 0, "remaining_balance": amount}
    assert any("charge_amount" in error for error in DEFAULT_RECORD_VALIDATOR.validate(row))


@pytest.mark.parametrize("field", ["patient_id", "patient_name", "claim_lifecycle_id"])
@pytest.mark.parametrize("token", ["NaN", "Infinity", "1e999"])
def test_invalid_json_number_tokens_rejected_in_text_fields(tmp_path: Path, field: str, token: str) -> None:
    from etl.billing_normalizers import DEFAULT_NORMALIZER_REGISTRY
    from tests.helpers import write_rmg_file

    source = tmp_path / "bad_tokens.json"
    write_rmg_file(source, {field: "__TOKEN__"})
    source.write_text(source.read_text(encoding="utf-8").replace('"__TOKEN__"', token), encoding="utf-8")
    row, = DEFAULT_NORMALIZER_REGISTRY.normalize_file_rows(source, load_order=1)
    errors = DEFAULT_RECORD_VALIDATOR.validate(row)
    assert any(field in error for error in errors), errors


@pytest.mark.parametrize("field", ["patient_name", "patient_id", "provider_name"])
def test_nul_bytes_rejected_in_text_fields(field: str) -> None:
    secret = "private\x00value"
    errors = DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), field: secret})
    assert errors == [f"Invalid field type: {field} (expected text or a number)."]
    assert "private" not in errors[0]


@pytest.mark.parametrize("field", ["provider_type", "provider_address", "provider_phone"])
@pytest.mark.parametrize("value", [True, ["x"], {"k": "v"}])
def test_provider_metadata_fields_reject_non_text_values(field: str, value: object) -> None:
    errors = DEFAULT_RECORD_VALIDATOR.validate({**sample_row(), field: value})
    assert errors == [f"Invalid field type: {field} (expected text or a number)."]


def test_negative_zero_normalizes_to_positive_zero() -> None:
    import math
    from etl.json_files import exact_float

    value = exact_float("-0.0")
    assert value == 0.0 and math.copysign(1.0, value) > 0
