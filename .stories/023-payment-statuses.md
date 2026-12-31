# 023 Additional payment statuses

**Status** — Done

As a billing analyst, I want to distinguish claims awaiting payment, settlements, write-offs and credits so I can follow up on the right claims.

## Acceptance criteria

- Accept the same labels in RMG `payment_status` and SVP `claim_state`. Ignore case and surrounding whitespace. Store accepted incoming labels in the spelling below. Reject missing, non-text and unknown values.
- Use the [net charge](022-write-offs-and-adjustments.md) and insurer and patient payments less [refunds](024-refunds-and-overpayments.md). Existing split and balance checks still apply. The one-cent comparison tolerance cannot qualify a new status when the payment and balance disagree about settlement.
- A real change of status increments the claim version. A change of letter case alone keeps the same version. Rejecting a change preserves the earlier claim, flags it and leaves totals untouched until corrected.
- Apply the same financial checks to saved claims before generating reports, recovering a batch or loading PostgreSQL. Existing Pending and Complete batches stay readable. Replaying a rejected update with a different spelling of the same recognized status retains one rejection and its original evidence. Recovery checks the historical rejection count using the saved spellings.
- The Claims status filter selects exact matches across all pages, works with search and patient selection and leaves overall totals unchanged.

| Status | Required amounts |
|---|---|
| Pending | Keep existing behavior for any reconciled claim. |
| Complete | Zero balance or credit, as before. |
| Unpaid | No payments, positive net charge and positive balance. |
| Partially Paid | Payments greater than zero and below the net charge, with a positive balance. |
| Paid | Payments equal a positive net charge and the balance is zero. |
| Written Off | Positive write-off, payments equal the resulting net charge and the balance is zero. A full write-off can settle a claim without payment. |
| Overpaid | Payments exceed the net charge and the balance is negative. |

## Code and checks

- `etl/billing_validators.py`, `etl/etl_merge_medical_billing.py`, `etl/json_files.py`, `etl/claim_ledger.py`, `etl/recovery.py`, `db/load_claims.py`, `ui/`
- `tests/test_payment_statuses.py`, `tests/test_validators.py`, `tests/test_database.py`, `tests/test_ui.py`
- Browser check with 201 Paid claims and one of each other new status. Verify filtering, pagination, search, patient drill-down and unchanged totals.
