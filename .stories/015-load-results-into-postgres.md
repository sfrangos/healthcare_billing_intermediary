# 015 Load results into PostgreSQL

**Status:** Done

As a developer, I want the consolidated claims in PostgreSQL, so that reports and other tools can query them.

## Acceptance criteria

- Given an empty database, when I run the setup script, then the patient, claim and payment transaction tables are created.
- Given a finished run, when I load it, then every consolidated claim is in the database.
- Given I load the same run twice, then no claim is duplicated.
- Given a load that fails half way, then the database is unchanged.

## Code

- `db/schema.sql` for new tables and `db/upgrade_022.sql`, `db/upgrade_024.sql`, `db/upgrade_025.sql`, `db/upgrade_026.sql` and `db/upgrade_027.sql` for existing tables
- `db/setup_database.py`
- `db/load_claims.py`
- Tests: `tests/test_database.py`, which need a PostgreSQL server
