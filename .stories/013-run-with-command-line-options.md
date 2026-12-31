# 013 Run with command line options

**Status:** Done

As an operator, I want to choose folders and preview a run from the command line, so that I can use the pipeline without editing code.

## Acceptance criteria

- Given `--help`, then usage is printed and no file changes.
- Given `--input` and `--output` folders, then the pipeline uses that pair. A single custom folder is refused except for `--retention-report DAYS --input FOLDER`.
- Given an invalid option or value, then the error omits the supplied text.
- Given `--dry-run`, then the counts are printed and no file changes.
- Given an error such as no input files, then a one-line message is printed instead of a traceback, and the exit code is not 0.

## Code

- `main.py`
- Tests: `tests/test_cli.py`, `tests/test_data_protection.py`
