# 016 Run the tests on every push

**Status:** Built, not yet run on GitHub

As a developer, I want GitHub to run the tests on each push, so that a broken change is caught before it is merged.

The workflow runs on Python 3.10 and 3.14 with a PostgreSQL server for the database tests. `requirements.txt` pins the versions the tests passed with.

## Acceptance criteria

- Given a push or pull request, then GitHub runs the tests on the oldest and newest supported Python versions.
- Given a failing test, then the pull request shows it.
- Given a fresh install, then it uses tested package versions.

## Code

- `.github/workflows/tests.yml`
- `requirements.txt`
