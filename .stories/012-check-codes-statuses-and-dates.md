# 012 Check codes, statuses and dates

**Status:** Open  
**Priority:** Medium

As a billing analyst, I want impossible codes, statuses and dates rejected, so that payers do not return the claims later.

## Today

These values are all accepted today: a missing or misspelled `payment_status`, a `cpt_code` of `nonsense`, a missing `icd10_code`, and a `service_date` in 2099 or before the patient was born. A status of `complete` in lower case also skips the balance check for completed claims.

## Acceptance criteria

- Given a `payment_status` outside the agreed list, then the record is rejected. Upper and lower case are treated the same.
- Given a CPT or ICD-10 code in the wrong format, then the record is rejected.
- Given a `service_date` in the future or before `date_of_birth`, then the record is rejected.

## Before starting

Which statuses do providers use besides Pending and Complete?

## Code

- `etl/billing_validators.py`
