# 026 Payment dates and references

**Status** — Done

As a billing analyst, I want to find payments and refunds by provider date or reference and correct their details without creating another cash movement.

## Acceptance criteria

- RMG and SVP accept [independent dates and references](../README.md#payment-dates-and-references) for each insurer payment, patient payment, insurer refund and patient refund. Both fields are optional. [Story 027](027-payment-methods.md) adds an optional method to each transaction. A new transaction starts with unknown details unless supplied, including when it is an opening balance or reversal.
- A date must be a real, zero-padded YYYY-MM-DD on or before today. A reference must be nonblank printable text. Preserve case, punctuation and leading zeros. Never guess a date or use a reference as an identifier.
- Apply each supplied field to the latest [transaction](025-payment-history.md) for that claim, payer and kind in accepted version order. When its amount changed, this is the new transaction. Otherwise correct the existing entry, keeping its ID, amount, opening flag, original version and source. Missing or null fields leave existing details alone.
- An actual correction increments the claim version once. Equivalent replays do not. Invalid details or details without a matching movement reject the entire update, preserve the last valid claim and flag it for correction. Error messages omit the submitted values.
- Publish schema 3.4. Include nullable `transaction_date` and `reference` on each transaction in consolidated and patient reports. Read older reports with unknown details. Check saved history during reporting, recovery and database loads.
- Show and search dates and references in Transactions. Keep them out of summary totals. Upgrade existing PostgreSQL transaction rows with nulls and preserve transaction IDs on reload.

## Example

A patient pays $20 and the file supplies reference `00042`. The next file repeats $20 and adds the date. Both details belong to the same entry. If a later file reports $30 without details, the new $10 entry has an unknown date and reference.

## Checks

- `tests/test_payment_details.py`, `tests/test_ui.py`, `tests/test_database.py`
- `db/upgrade_026.sql` applies after the payment transaction table exists.
