# 016 Run the tests on every push

**Status:** Open  
**Priority:** Medium

As a developer, I want GitHub to run the tests on each push, so that a broken change is caught before it is merged.

## Today

The tests run only when someone remembers to. `requirements.txt` does not pin versions, so a new release of a package can break a fresh install.

## Acceptance criteria

- Given a push or pull request, then GitHub runs the tests on the oldest and newest supported Python versions.
- Given a failing test, then the pull request shows it.
- Given a fresh install, then it uses tested package versions.

## Code

- `.github/workflows/`, which does not exist yet
- `requirements.txt`
