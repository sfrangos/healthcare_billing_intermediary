# 017 Summarize money owed

**Status:** Done

As a billing manager, I want totals by payer and by provider, so that I can see who owes the most and follow up there first.

## Acceptance criteria

- Given a consolidated file, then a summary shows claim count, gross charges, adjustments, write-offs, net charges, gross payments, refunds, net payments, credits and the balance for each payer and each provider.
- Given the summary, then its totals match the consolidated file to the cent.

## Code

- `etl/build_billing_summary.py`
- `etl/money.py`
- Tests: `test_summary_groups_by_payer_and_provider`, `test_summary_totals_are_exact_to_the_cent`
