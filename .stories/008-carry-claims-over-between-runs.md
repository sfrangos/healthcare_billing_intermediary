# 008 Carry claims over between runs

**Status:** Open  
**Priority:** High

As a billing analyst, I want new files added to the claims I already have, so that I can process a daily delivery without reloading every older file.

## Today

Each run builds the output only from the files it reads. Processing one new file replaces the consolidated file with that file's claims alone.

## Acceptance criteria

- Given an existing consolidated file, when I process one new file, then the earlier claims are still in the output.
- Given a new file updates an earlier claim, then the new version replaces it.
- Given I ask for a full rebuild, then the output comes only from the files in that run, as it does today.

## Before starting

Should adding or rebuilding be the default?

## Code

- `build_fresh_consolidated` in `etl/etl_merge_medical_billing.py`
