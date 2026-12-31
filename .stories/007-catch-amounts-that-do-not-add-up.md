# 007 Catch amounts that do not add up

**Status:** Open  
**Priority:** High

As a billing analyst, I want claims with inconsistent totals rejected, so that wrong balances never reach a payer or a patient.

## Today

The validator checks each amount on its own but never compares the totals. In the sample data, claim `RMG-0103` has a charge of 210, split into 260 for the insurer and 40 for the patient, and it is accepted. Negative payments are accepted too.

## Acceptance criteria

- Given `insurance_due` plus `patient_responsibility` differs from `charge_amount` by more than one cent, then the record is rejected with both totals in the reason.
- Given `charge_amount` minus both payments differs from `remaining_balance` by more than one cent, then the record is rejected.
- Given a negative `insurance_paid` or `patient_paid`, then the record is handled by an agreed rule.

## Before starting

Do providers send adjustments, write-offs or refunds? If so, these rules need a field for them.

## Code

- `etl/billing_validators.py`
