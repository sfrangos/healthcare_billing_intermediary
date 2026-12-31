# 005 List patients from PostgreSQL

**Status:** Done

As a developer, I want to print every row of the `patients` table, so that I can check what is in the database.

`python -m db.setup_database` creates the table and `python -m db.load_claims` fills it.

## Acceptance criteria

- Given the `PG*` environment variables point at a database with a `patients` table, when I run `python -m db.query_patients`, then it prints only the row count. Add `--show-details` to print every row in an authorized terminal.
- Given `--show-details` and an empty table, then it prints `No records found in table: patients`.

## Code

- `db/query_patients.py`
- `db/postgres_connection.py`
- Test: `test_patients_are_printed`
