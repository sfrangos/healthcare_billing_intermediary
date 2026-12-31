# 002 Reject invalid records

**Status:** Done

As a billing analyst, I want bad records kept out of the consolidated file and listed with their reasons, so that I can send them back to the provider for correction.

## Acceptance criteria

- Given a record that breaks any rule under "Validation Rules" in the project README, then it goes to `medical_billing_erroneous.json` and not to the consolidated file.
- Given a record that breaks several rules, then every reason is listed, not only the first.
- Given a rejected record, then its entry includes the source file name and the full record.

## Code

- `etl/billing_validators.py`
- Tests: `test_validator_accepts_valid_row`, `test_validator_rejects_missing_id_and_bad_date`, `test_validator_rejects_numeric_type_mismatch`
