# 032 Fix code review findings

**Status** — Done

As a billing operations owner, I want the findings from the code review of stories 030 and 031 fixed, so that the hardening does not lose records or lock me out of earlier results.

## Acceptance criteria

- The operator check refuses a local administrator running without elevation. Windows marks that group deny-only, and the previous lookup missed it.
- A rejected claim ID that is an invalid number, such as `1e999`, keeps one billing ID before and after saving, so recovery checks and backups pass. The next import repairs ledgers saved with the earlier ID.
- Ledgers saved with a structured provider address, type or phone still open. New deliveries must send these as text or numbers.
- A provider's accepted claim never clears another provider's rejection, whichever arrived first. Resending an existing claim does not clear a collision.
- The page reports an incomplete answer from the server and does not show an empty ledger.
- The PostgreSQL loader refuses objects, lists and booleans in text columns.

## Checks

- `tests/test_consolidation.py`, `tests/test_recovery.py`, `tests/test_database.py`, `tests/check_workstation.ps1`
