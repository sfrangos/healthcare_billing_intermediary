# 004 View claims by patient

**Status:** Done

As a patient services representative, I want claims grouped under each patient, so that I can answer a billing question without searching the whole claims list.

## Acceptance criteria

- Given a consolidated file, then `medical_billing_patient_view.json` has one entry for each combination of patient ID, name and date of birth.
- Given a patient with several claims, then the claims are sorted by service date and `total_claims` matches the list.
- Given an SVP claim, then it shows its `claim_tracking_id`.
- Given a finished view, then patients are sorted by name.
- Given an existing consolidated file, when I run `python -m etl.build_patient_claims_view`, then only the patient view is rebuilt.

## Code

- `etl/build_patient_claims_view.py`
