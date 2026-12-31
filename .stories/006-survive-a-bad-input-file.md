# 006 Survive a bad input file

**Status:** Done

As a billing analyst, I want one unreadable input file to leave everything else intact, so that a provider's mistake does not cost me the claims from other providers.

The pipeline reads every input file before it changes anything. It then writes the output, and marks the files `.processed` last. If any file is malformed or has an unknown schema, the run stops. The terminal identifies the file by its position in sorted order. The authorized page can show its name.

## Acceptance criteria

- Given a run that fails on any input file, then the previous output files are still there.
- Given a run that fails on any input file, then no input file has been renamed to `.processed`.
- Given an input file that cannot be renamed, then no input file stays marked `.processed`.
- Given I fix or remove the bad file and run again, then the claims from every other file are in the output.

## Code

- `build_consolidated` in `etl/etl_merge_medical_billing.py`
- Tests: `test_bad_input_file_changes_nothing_and_rerun_recovers`, `test_failed_write_keeps_earlier_results_and_inputs`, `test_failed_rename_leaves_every_input_unprocessed`
