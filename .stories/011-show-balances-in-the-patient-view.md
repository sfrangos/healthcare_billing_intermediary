# 011 Show balances in the patient view

**Status:** Open  
**Priority:** Medium

As a patient services representative, I want to see what a patient has paid and still owes, so that I can answer the most common billing question from one file.

## Today

The patient view leaves out `insurance_due`, `patient_paid` and `remaining_balance`, and has no totals per patient.

## Acceptance criteria

- Given a claim in the patient view, then it shows `insurance_due`, `patient_paid` and `remaining_balance`.
- Given a patient with several claims, then the patient entry shows the total charged, paid and remaining.

## Code

- `etl/build_patient_claims_view.py`
