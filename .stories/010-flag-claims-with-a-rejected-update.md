# 010 Flag claims with a rejected update

**Status:** Open  
**Priority:** Medium

As a billing analyst, I want to know when a claim's latest update was rejected, so that I do not act on an old balance.

## Today

When a newer version is invalid, the older valid version stays in the consolidated file with nothing to show it is out of date.

## Acceptance criteria

- Given a rejected update to a claim in the consolidated file, then that claim is marked as having a rejected update.
- Given a later valid version arrives, then the mark is gone.
- Given a finished run, then the summary counts the marked claims.

## Code

- `build_fresh_consolidated` in `etl/etl_merge_medical_billing.py`
