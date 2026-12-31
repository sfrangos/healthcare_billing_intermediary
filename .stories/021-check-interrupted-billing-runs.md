# 021 Check interrupted billing runs

**Status** — Done

As a billing operator, I want to inspect the last published batch after an interruption so I can decide what to preserve and reconcile before restarting.

## Acceptance criteria

- `python main.py --check-recovery` uses the usual private folders or a paired `--input` and `--output`. It cannot be combined with another action.
- Inspection creates no files, folders or locks. It leaves pending inputs, archives, reports and recovery artifacts in place. Diagnostics omit patient values, file names and paths.
- Report counts of locks, staging directories, backups, temporary files, pending inputs and archives. Any recovery artifact, unsafe file or observed change during inspection requires review. A lock may belong to an active writer.
- Validate the claims and rejections as a pair. Cross-check rejected records against their source fields and recalculate rejected update flags. Reconcile batch counts and check for the latest batch's nonempty processed files, including numbered archives.
- Recalculate the patient view and billing summary in memory and compare their contents with the published reports. A missing, damaged or inconsistent report requires review.
- Return 0 only for a complete, consistent batch with no warnings. Return 1 for problems or an incomplete check and 2 for invalid options.

## Limits

This is a read-only consistency check. It cannot prove archive contents, establish that a writer has stopped or determine whether replaying a pending file is safe. See [the recovery procedure](../README.md#check-an-interrupted-run).

## Code and checks

- `main.py`, `etl/recovery.py`, `etl/etl_merge_medical_billing.py`, `etl/build_patient_claims_view.py`, `etl/json_files.py`, `etl/billing_normalizers.py`
- `tests/test_recovery.py`, `tests/test_cli.py`, `tests/test_consolidation.py`
