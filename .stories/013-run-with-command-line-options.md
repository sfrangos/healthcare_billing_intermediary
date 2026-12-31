# 013 Run with command line options

**Status:** Open  
**Priority:** Medium

As an operator, I want to choose folders and preview a run from the command line, so that I can use the pipeline without editing code.

## Today

`main.py` ignores its arguments. Even `python main.py --help` runs the pipeline and renames the input files.

## Acceptance criteria

- Given `--help`, then usage is printed and no file changes.
- Given `--input` and `--output` folders, then those are used instead of the defaults.
- Given `--dry-run`, then the counts are printed and no file changes.
- Given an error such as no input files, then a one-line message is printed instead of a traceback, and the exit code is not 0.

## Code

- `main.py`
- `etl/paths.py`
