# 020 Keep claims and corrections distinct

**Status:** Done

As a billing analyst, I want an update to affect only the claim and patient it belongs to, so I can trust the balances and the list of unresolved errors.

## Acceptance criteria

- Changing a dollar amount from 175 to 175.0 leaves the version unchanged. Amounts must fit the database precision, and rejected amounts must remain readable JSON.
- Numeric zero is a valid identifier. Blank and boolean values cannot identify a patient or claim.
- A rejected update with no tracking ID can be linked by a unique provider record. A correction can change that record ID. An ambiguous match leaves the rejection unresolved.
- Providers without identifiers are grouped by name.
- Each table can show all matches, including more than 200 rows with identical visible values. Search starts at the first page.
- Loading a claim preserves unrelated patients. Database diagnostics omit patient values.

## Code

- `etl/claim_ledger.py`, `etl/billing_validators.py`, `etl/build_billing_summary.py`, `db/load_claims.py`, `ui/app.js`
- `tests/test_consolidation.py`, `tests/test_validators.py`, `tests/test_views.py`, `tests/test_database.py`
- Browser check with 401 matching rows. Verify that Next reaches the last row, Previous returns to the second page and a new search returns to the first.
