# 025 Payment history and transaction tracking

**Status** — Done

As a billing analyst, I want to trace each claim's payments and refunds to the accepted snapshots that changed them and reconcile the history with cash held.

## Acceptance criteria

- For both input schemas, record nonzero initial payments and refunds as opening balances. Start an unpaid claim with an empty history. For existing 3.0 through 3.2 claims, open at the last known version and source file. Never infer transaction dates. [Story 026](026-payment-dates-and-references.md) adds provider-supplied dates and references.
- For each subsequent accepted version, record one signed change per affected payer and kind. A payment increases cash, a refund decreases it, and a reduction in either cumulative amount reverses its sign. Retain simultaneous changes even if they cancel out.
- Store a stable transaction ID, payer (Insurer or Patient), kind (Payment or Refund), signed amount, opening flag, claim version and source filename. Keep entries in version order. Retain original IDs and sources through replays. Identical ordered inputs produce identical IDs on rebuild.
- Rejected updates, equivalent replays, status changes and noncash changes create no transactions. Keep current balances and totals based on the latest accepted amounts. Preserve claim identity across changed record IDs.
- Schema 3.3 includes `payment_history` on each consolidated claim and patient-view claim and `total_transactions` in the batch summary. Validate ordering, IDs, amounts and reconciliation of all four cumulative fields before appending, reporting or loading. Recovery checks both saved claims and patient reports.
- On the local page, open a single history from Claims or search all Transactions by ID or file. Paginate results and clear history when the page locks.
- PostgreSQL stores one row per transaction linked to its claim. Upgrading existing rows creates matching openings. Reloading a batch cannot duplicate transactions. Update claims and histories together or roll back both.

## Example

The first snapshot reports $50 from the patient. The next reports $60 paid and $5 refunded. A correction reduces the refund to $3. The four entries are +$50 opening, +$10 payment, −$5 refund and +$2 refund correction. Net paid is $57.

## Checks

- `tests/test_payment_history.py`, `tests/test_refunds.py`, `tests/test_adjustments.py`, `tests/test_ui.py`, `tests/test_database.py`
- `db/upgrade_025.sql` upgrades existing databases after the refund columns are present.
