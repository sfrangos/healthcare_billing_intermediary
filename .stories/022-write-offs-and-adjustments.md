# 022 Write-offs and adjustments

**Status** — Done

As a billing analyst, I want to reconcile gross charges with adjustments and write-offs so that the amount owed is accurate and payments remain separate.

## Acceptance criteria

- Accept optional cumulative `adjustment_amount` and `write_off_amount` from RMG and `adjustment_amt` and `write_off_amt` from SVP. Omitted amounts default to zero. Reject nulls, booleans, non-numbers, non-finite amounts, fractional cents and amounts outside the database range.
- A positive adjustment increases the charge. A negative adjustment reduces it. Write-offs and the net charge must be nonnegative.
- Net charge equals gross charge plus the signed adjustment minus the write-off. Insurer due plus patient responsibility must equal the net charge. Subtract both payments from the net charge to check the remaining balance. Keep the one-cent tolerance for both comparisons.
- Report adjustments and write-offs separately from cash paid. Show gross, signed adjustments, write-offs, net, payments and balance for claims, patients, payers, providers and the overall batch on the local page. Label negative balances as credits. Stop publication if a numeric total would lose cents.
- A new claim snapshot replaces the prior amounts. An unchanged replay keeps its version. A rejected change preserves the last accepted values and flags the claim until corrected.
- New reports use schema 3.1. Existing 3.0 batches remain readable and pass recovery when intact. Loading a prior claim into PostgreSQL uses zero defaults. Upgrading an existing database preserves its rows.

## Example

A $175 charge with a −$5 adjustment and a $10 write-off leaves $160 to split between insurer and patient. With $100 from the insurer and $10 from the patient, the balance is $50.

## Code and checks

- `etl/billing_normalizers.py`, `etl/billing_validators.py`, `etl/claim_ledger.py`, `etl/money.py`, `etl/json_files.py`, `etl/recovery.py`, the report builders and `ui/`
- `db/schema.sql`, `db/upgrade_022.sql`, `db/load_claims.py`
- `tests/test_adjustments.py`, `tests/test_views.py`, `tests/test_ui.py`, `tests/test_database.py`
