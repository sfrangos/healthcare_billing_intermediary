# 003 Keep the latest version of a claim

**Status:** Done

As a billing analyst, I want only the newest version of each claim, so that balances and statuses are current and no claim is counted twice.

## Acceptance criteria

- Given the same claim in two input files, then the version from the later file is kept. Files load in file name order.
- Given an RMG record, then it is matched on `claim_lifecycle_id`.
- Given an SVP record, then it is matched on `claim_tracking_id`.
- Given an invalid newer version of a claim, then the older valid version stays in the consolidated file.
- Given a finished run, then `etl_summary.replacements_applied` holds the number of versions that were replaced.

## Code

- `claim_key` and `ClaimLedger` in `etl/claim_ledger.py`
- Tests: `test_claim_key_prefers_the_tracking_id`, `test_new_file_updates_an_earlier_claim`
