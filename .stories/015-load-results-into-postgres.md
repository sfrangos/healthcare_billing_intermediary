# 015 Load results into PostgreSQL

**Status:** Open  
**Priority:** Medium

As a developer, I want the consolidated claims in PostgreSQL, so that reports and other tools can query them.

## Today

The repo can connect to PostgreSQL, but it has no table definitions and the pipeline never writes to the database.

## Acceptance criteria

- Given an empty database, when I run the setup script, then the patient and claim tables are created.
- Given a finished run, when I load it, then every consolidated claim is in the database.
- Given I load the same run twice, then no claim is duplicated.
- Given a load that fails half way, then the database is unchanged.

## Before starting

Needs the permanent claim ID from story 009.

## Code

- `db/postgres_connection.py`
