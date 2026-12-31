# 014 Protect patient data

**Status:** Open  
**Priority:** High

As a compliance owner, I want real patient data kept out of Git and limited to the people who need it, so that a routine commit cannot expose it.

## Today

The input and output folders are tracked by Git and this repo is public. The files hold names, dates of birth and diagnosis codes in plain text. The sample data is safe to share only as long as it is made up.

## Acceptance criteria

- Given real files in the input or output folder, then Git ignores them. Sample files live in a separate folder.
- Given a run, then the log contains no patient names, dates of birth or diagnoses.
- Given real data will be used, then storage, access and retention rules are written down first.

## Before starting

Will this ever process real patient data? If so, have a privacy or compliance specialist review it before then.

## Code

- `.gitignore`
- `etl/paths.py`
- `db/query_patients.py`, which prints every patient row
