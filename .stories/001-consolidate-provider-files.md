# 001 Consolidate provider files

**Status:** Done

As a billing analyst, I want files from different billing systems merged into one format, so that I can work with every claim in the same place.

## Acceptance criteria

- Given `.json` files in `billing_input_files/`, when I run `python main.py`, then the valid claims are written to `billing_output_files/medical_billing_consolidated.json`.
- Given a file with a top-level `billing_entries` key, then the pipeline reads it as `schema_rmg`.
- Given a file with a top-level `claims_payload` key, then the pipeline reads it as `schema_svp`.
- Given a file has been read, then it is renamed with a `.processed` suffix and the next run skips it.
- Given no unprocessed `.json` files, then the run stops with `No JSON input files found` and leaves the existing output alone.

## Code

- `etl/billing_normalizers.py`
- `etl/etl_merge_medical_billing.py`
- Test: `test_input_files_skip_processed_and_other_types`
