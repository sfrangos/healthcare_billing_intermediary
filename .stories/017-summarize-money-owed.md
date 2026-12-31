# 017 Summarize money owed

**Status:** Open  
**Priority:** Low

As a billing manager, I want totals by payer and by provider, so that I can see who owes the most and follow up there first.

## Today

The output lists individual claims. The totals have to be added up in another tool.

## Acceptance criteria

- Given a consolidated file, then a summary shows claim count, amount charged, paid and remaining for each payer and each provider.
- Given the summary, then its totals match the consolidated file to the cent.

## Before starting

Do story 007 first, so the totals can be trusted.

## Code

- `etl/`, as a new step beside `build_patient_claims_view.py`
