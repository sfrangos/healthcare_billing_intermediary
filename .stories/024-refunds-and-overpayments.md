# 024 Refunds and overpayments

**Status** — Done

As a billing analyst, I want to reconcile refunds with the payer who overpaid and identify outstanding credits even when other claims have balances due.

## Acceptance criteria

- Either insurer or patient can pay more than their share. Keep gross payments unchanged. RMG uses `insurance_refund` and `patient_refund`. SVP uses `insurer_refund_amt` and `member_refund_amt`. These cumulative amounts default to zero on each snapshot. Require nonnegative money with at most two decimal places and ten whole digits.
- Cap each refund at that party's payment above their share. Combined refunds cannot exceed gross payments above the [net charge](022-write-offs-and-adjustments.md). Neither cap allows a one-cent overrun.
- Subtract refunds from gross payments to check [payment status](023-payment-statuses.md) and balance. A positive refund requires an exact balance. A partial refund can leave an Overpaid claim. A full refund can settle it as Paid or Written Off.
- Report gross payments, refunds, net payments, outstanding credits and signed balances by patient, payer, provider and batch. Sum positive credits claim by claim. Show each refund separately on the claim and hide the payment bar while credits remain. Distinguish calculated credit from reported balance and flag one-cent differences.
- Replace cumulative amounts on update. Replaying a snapshot preserves its version. A rejected refund flags the previous claim and preserves its amounts until corrected.
- Publish schema 3.2. Recover intact 3.0 and 3.1 batches with zero refunds. Validate saved claims before reporting or loading. Upgrade existing PostgreSQL rows with zero refunds using `db/upgrade_024.sql`.

## Example

A $175 net charge is split $130 to insurance and $45 to the patient. If they pay $150 and $30 respectively, the insurer has paid $20 extra, but the claim has only $5 credit. Only the insurer can receive a refund, up to $5. Returning $3 leaves $177 net paid and a $2 credit.

## Checks

- `tests/test_refunds.py` covers both inputs, refund caps, statuses, rejected changes, totals and recovery.
- `tests/test_adjustments.py`, `tests/test_views.py`, `tests/test_database.py` and `tests/test_ui.py` cover compatibility, the database upgrade and the local page.
