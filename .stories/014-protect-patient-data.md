# 014 Protect patient data

**Status:** Built, needs a compliance review

As a compliance owner, I want real patient data kept out of Git and limited to the people who need it, so that a routine commit cannot expose it.

Git ignores the input and output folders. Made-up claims are in `sample_data/`. The log and the database loader's errors leave out patient details.

## Acceptance criteria

- Given real files in the input or output folder, then Git ignores them. Sample files live in a separate folder.
- Given a run, then the log contains no patient names, dates of birth or diagnoses.
- Given real data will be used, then storage, access and retention rules are written down first.

## Still to do

The last criterion is not met. The storage, access and retention rules have to be written, and a privacy or compliance specialist should review them, before anyone uses real patient data.

## Code

- `.gitignore`
- `etl/paths.py`
- `db/load_claims.py`
- Tests: `test_git_ignores_real_data`, `test_output_and_log_hold_no_paths_or_patient_details`, `test_load_error_does_not_show_patient_details`
