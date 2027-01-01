# 031 Protect claims from ID collisions and malformed input

**Status** — Done

As a billing analyst, I want one provider's file to leave other providers' claims alone, and one malformed record to leave the rest of its batch alone.

## Acceptance criteria

- A claim ID already used by another provider is rejected. The existing claim keeps its version, payments and flag. The rejection stays listed until its own provider's record is corrected.
- Existing billing IDs, transaction IDs and database rows keep their values. No migration is needed.
- An unpaired Unicode surrogate in an identifier or name rejects that record. Previously one in an identifier stopped the whole batch. File names containing one are refused.
- Values nested beyond 50 levels stop the run with an error for that file, in place of an uncaught recursion error.
- Numeric record IDs above 2^53 keep every digit in the Rejected list.

## Limits

- Records without a provider ID cannot be checked for collisions.
- Claims merged by an earlier collision cannot be separated automatically. Rebuild from the original files and review the rejections.
- A ledger saved earlier with broken Unicode in a name or identifier must be rebuilt from its source files.

## Checks

- `tests/test_consolidation.py`, `tests/test_ui.py`
