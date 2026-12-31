# 010 Flag claims with a rejected update

**Status:** Done

As a billing analyst, I want to know when a claim's latest update was rejected, so that I do not act on an old balance.

The mark is `has_rejected_update`. The summary count is `claims_with_rejected_update`. A rejected record is matched on its claim ID. Only a record with no usable claim ID is matched on the provider's record ID, because providers may reuse those.

## Acceptance criteria

- Given a rejected update to a claim in the consolidated file, then that claim is marked as having a rejected update.
- Given a later valid version arrives, then the mark is gone.
- Given a finished run, then the summary counts the marked claims.

## Code

- `ClaimLedger` in `etl/claim_ledger.py`
- Tests: `test_rejected_update_flags_the_claim_until_a_valid_one_arrives`, `test_rejected_update_without_a_claim_id_is_matched_by_record_id`, `test_reused_record_id_does_not_mix_up_different_claims`
