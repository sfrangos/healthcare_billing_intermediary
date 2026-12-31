# 027 Payment methods

**Status** — Done

As a billing analyst, I want to find payments and refunds by method and correct the method without changing the amount or transaction ID.

## Acceptance criteria

- RMG and SVP accept an optional [method](../README.md#payment-methods) for each insurer payment, patient payment, insurer refund and patient refund.
- Accept Cash, Check, Credit Card, Debit Card, ACH, EFT, Wire Transfer, Digital Wallet and Other. Ignore case and surrounding spaces. Store the spelling listed here. A missing method stays unknown and is distinct from Other.
- Follow the [transaction detail rules](026-payment-dates-and-references.md). Each new movement starts with its own details. A method supplied without a change in the amount corrects only the newest matching entry. Keep the ID, version, source, amount and any omitted date or reference. Omission or null leaves an existing method unchanged.
- A correction advances the claim version once. Equivalent replays do not. Unknown labels, non-text methods and unmatched details reject the entire update without exposing the submitted value in diagnostics. Preserve any earlier accepted claim and its totals. Rejected replays differing only in recognized method spelling keep the first rejection and its original evidence.
- Publish schema 3.5. Each history entry in the ledger and patient report has a nullable `payment_method`. Read older batches with unknown methods. Validate saved entries before reporting or loading and compare methods during recovery.
- Display and search methods on the Transactions page. An exact filter includes only matching transactions across pages and combines with search and single-claim history. Keep all-claim totals unchanged.
- Store canonical values in PostgreSQL. The upgrade preserves existing transaction rows and leaves their methods null.

## Example

An insurer pays by EFT and the patient pays by debit card. A later patient refund by check gets its own method. Correcting the refund to Cash leaves both original payments untouched.

## Checks

- `tests/test_payment_methods.py`, `tests/test_payment_details.py`, `tests/test_ui.py`, `tests/test_database.py`
- `db/upgrade_027.sql` applies to existing payment transaction tables.
