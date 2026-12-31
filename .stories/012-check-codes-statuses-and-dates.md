# 012 Check codes, statuses and dates

**Status:** Done

As a billing analyst, I want impossible codes, statuses and dates rejected, so that payers do not return the claims later.

## Acceptance criteria

- Given a `payment_status` outside the agreed list, then the record is rejected. Upper and lower case are treated the same.
- Given a CPT or ICD-10 code in the wrong format, then the record is rejected.
- Given an ID, name, payer, department or service that is not text or a number, then the record is rejected.
- Given a `service_date` in the future or before `date_of_birth`, then the record is rejected.

## Assumption to confirm

Only Pending and Complete are accepted, because those are the only statuses in the sample data. If providers send others, add them to `ALLOWED_STATUSES`. Codes are checked for format only, so a well-formed code that does not exist is accepted.

## Code

- `etl/billing_validators.py`
- Tests: `test_unknown_status_is_rejected`, `test_status_ignores_case`, `test_lower_case_complete_still_needs_a_zero_balance`, `test_code_formats`, `test_text_fields_must_not_hold_objects_or_lists`, `test_service_date_must_not_be_in_the_future`, `test_service_date_must_not_be_before_birth`
