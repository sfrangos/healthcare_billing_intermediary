# 005 List patients from PostgreSQL

**Status:** Needs a database check

As a developer, I want to print every row of the `patients` table, so that I can check what is in the database.

The pipeline does not use this script, and nothing in this repo creates the `patients` table. It has to exist in your database already.

## Acceptance criteria

- Given the `PG*` environment variables point at a database with a `patients` table, when I run `python -m db.query_patients`, then it prints the row count and each row.
- Given the table is empty, then it prints `No records found in table: patients`.

## Code

- `db/query_patients.py`
- `db/postgres_connection.py`
