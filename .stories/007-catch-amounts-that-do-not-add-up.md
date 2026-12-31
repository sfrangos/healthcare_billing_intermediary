# 007 Catch amounts that do not add up

**Status:** Done

As a billing analyst, I want claims with inconsistent totals rejected, so that wrong balances never reach a payer or a patient.

## Acceptance criteria

- Given `insurance_due` plus `patient_responsibility` differs from the net charge by more than one cent, then the record is rejected with both totals in the reason.
- Given the net charge minus payments after [refunds](024-refunds-and-overpayments.md) differs from `remaining_balance` by more than one cent, then the record is rejected with both totals in the reason.
- Given a positive refund, require the balance to match exactly.
- Given a negative `insurance_paid` or `patient_paid`, then the record is rejected.
- Given any amount is not a number, then the totals are not compared and only that problem is reported.

In the sample data this rejects claim `RMG-0103`, which has a charge of 210 split into 260 and 40.

## Amounts

Payments are running totals for the claim, so a negative one is an error. Net charge includes the [signed adjustment and write-off](022-write-offs-and-adjustments.md).

## Code

- `validate_amounts` in `etl/billing_validators.py`
- Tests: `test_validator_rejects_split_that_does_not_match_charge`, `test_validator_rejects_balance_that_does_not_match_payments`, `test_validator_rejects_negative_payment`, `test_totals_may_differ_by_one_cent`, `test_totals_are_not_compared_when_an_amount_is_not_a_number`
