# 019 Recover from a failed billing run

**Status:** Done

As a billing analyst, I want to retry a failed batch without losing the last set of results or processing an input twice.

## Acceptance criteria

- A failed report write or archive rename restores earlier outputs and leaves the original command-line inputs available. A browser upload leaves no new copies after a failure.
- A second writer cannot change folders in use by another batch.
- An incomplete, damaged or mismatched pair of claims and rejections stops an incremental run. An explicit rebuild can start over.
- A file with duplicate keys, both supported schemas or an invalid claims list stops the whole batch.

## Limits

A sudden shutdown can interrupt recovery. Use the [read-only recovery check](021-check-interrupted-billing-runs.md) and verify the outputs before clearing abandoned locks.

## Code

- `etl/run_files.py`, `etl/etl_merge_medical_billing.py`, `etl/pipeline.py`, `etl/billing_normalizers.py`, `ui/server.py`
- `tests/test_cli.py`, `tests/test_consolidation.py`, `tests/test_normalizers.py`, `tests/test_ui.py`
