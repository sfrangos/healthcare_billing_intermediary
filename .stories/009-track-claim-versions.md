# 009 Track a claim across updates

**Status:** Done

As a developer, I want one permanent ID and a real version number for each claim, so that other systems can follow it as it changes.

`internal_billing_id` is built from the claim's tracking ID, which stays the same across updates. IDs made before this change are different, so anything that stored them needs to be reloaded.

## Acceptance criteria

- Given two versions of a claim, then both have the same `internal_billing_id`.
- Given a claim that has been replaced once, then its `record_version` is 2.
- [Payment history](025-payment-history.md) follows the billing ID. Each transaction retains the version and filename that first recorded the change.

## Code

- `internal_billing_id` and `ClaimLedger` in `etl/claim_ledger.py`
- Tests: `test_update_keeps_the_id_and_raises_the_version`, `test_versions_count_within_one_run`, `test_resending_the_same_claim_is_not_a_new_version`, `test_carried_over_claims_get_current_ids`
