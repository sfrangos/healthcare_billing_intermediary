# 007 Catch amounts that do not add up

**Status:** Done

As a billing analyst, I want claims with inconsistent totals rejected, so that wrong balances never reach a payer or a patient.

## Acceptance criteria

- Given `insurance_due` plus `patient_responsibility` differs from `charge_amount` by more than one cent, then the record is rejected with both totals in the reason.
- Given `charge_amount` minus both payments differs from `remaining_balance` by more than one cent, then the record is rejected with both totals in the reason.
- Given a negative `insurance_paid` or `patient_paid`, then the record is rejected.
- Given any amount is not a number, then the totals are not compared and only that problem is reported.

In the sample data this rejects claim `RMG-0103`, which has a charge of 210 split into 260 and 40.

## Assumption to confirm

Payments are running totals for the claim, so a negative one is an error. The input has no field for write-offs or adjustments, so a claim that includes one is rejected unless the provider's balance already matches the payments. If providers send refunds or adjustments, these rules need to change.

## Code

- `_total_errors` in `etl/billing_validators.py`
- Tests: `test_validator_rejects_split_that_does_not_match_charge`, `test_validator_rejects_balance_that_does_not_match_payments`, `test_validator_rejects_negative_payment`, `test_totals_may_differ_by_one_cent`, `test_totals_are_not_compared_when_an_amount_is_not_a_number`
