# 008 Carry claims over between runs

**Status:** Done

As a billing analyst, I want new files added to the claims I already have, so that I can process a daily delivery without reloading every older file.

Adding is the default. `--rebuild` starts over. Rejected records also stay listed until a valid version of the claim arrives.

## Acceptance criteria

- Given an existing consolidated file, when I process one new file, then the earlier claims are still in the output.
- Given a new file updates an earlier claim, then the new version replaces it.
- Given I ask for a full rebuild, then the output comes only from the files in that run, as it does today.
- The claims and rejections must share a valid UTC timestamp. Both record counts must be integers matching the saved lists. If either check fails, preserve the earlier files and pending delivery.

## Code

- `build_consolidated` in `etl/etl_merge_medical_billing.py`
- `ClaimLedger` in `etl/claim_ledger.py`
- Tests: `test_new_file_is_added_to_earlier_claims`, `test_new_file_updates_an_earlier_claim`, `test_rebuild_uses_only_the_files_in_the_run`, `test_unreadable_earlier_results_stop_the_run`, `test_rejected_records_stay_listed_until_corrected`, `test_invalid_batch_counts_stop_import`, `test_ledger_pair_requires_a_batch_timestamp`
