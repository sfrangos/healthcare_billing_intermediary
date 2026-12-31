# 011 Show balances in the patient view

**Status:** Done

As a patient services representative, I want to see what a patient has paid and still owes, so that I can answer the most common billing question from one file.

## Acceptance criteria

- Given a claim in the patient view, then it shows `insurance_due`, `patient_paid` and `remaining_balance`.
- Given a patient with several claims, then the patient entry shows gross charges, adjustments, write-offs, net charges, gross payments, refunds, net payments, credits and remaining balance.

## Code

- `etl/build_patient_claims_view.py`
- `etl/money.py`
- Test: `test_patient_view_shows_balances_and_totals`
