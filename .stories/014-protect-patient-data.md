# 014 Protect patient data

**Status** — Implemented and tested. Deployment approval remains with the privacy and security owners.

As a compliance owner, I want patient information kept out of Git and routine diagnostics, with access restricted to authorized operators and documented rules for every copy.

## Acceptance criteria

- Live folders default to a per-user location outside the checkout. The pipeline blocks known Git and OneDrive destinations. Legacy files stay in place for controlled migration.
- Newly uploaded files and generated reports have owner-only permissions on POSIX. Operators verify existing permissions and Windows ACLs before real use.
- Routine logs, CLI errors and the default patient query omit identifiers, filenames, paths and record contents.
- Reading or adding results requires a valid browser session. The server binds to loopback and denies expired credentials. The page can be locked and clears idle sessions.
- Remote PostgreSQL connections require server certificate and hostname verification.
- [Patient data handling rules](../PRIVACY.md) cover storage, roles, access reviews, approved retention schedules, holds, disposal and incident response. An archive age report returns counts without deleting data.

## Deployment boundary

Use synthetic data until the organization documents its approvals, including encrypted storage, access auditing, retention periods and tested recovery. Those operational decisions cannot be made by repository tests.

## Code and checks

- `etl/paths.py`, `etl/run_files.py`, `etl/json_files.py`, `etl/diagnostics.py`, `etl/retention.py`, `main.py`
- `ui/server.py`, `ui/app.js`, `db/postgres_connection.py`, `db/query_patients.py`, `db/load_claims.py`
- `tests/test_data_protection.py`, `tests/test_ui.py`, `tests/test_database.py`, `tests/test_consolidation.py`
