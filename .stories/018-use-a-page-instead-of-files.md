# 018 Use a page instead of files

**Status:** Done

As a billing analyst, I want to add files and see the results on a simple page, so that I do not have to move files around or read the command line.

The page runs on the user's own computer with `python main.py --ui`, or by double-clicking `open_billing_page.bat` on Windows.

## Acceptance criteria

- Given I drop files on the page, then their claims are added to the earlier ones and the page shows the claims, patients, payers, providers and rejected records.
- Given one of the files cannot be read, or the results cannot be saved, then the page says why, the earlier results are unchanged, and no copy of the files is kept.
- Given two files with the same name, then neither is added and the page says why.
- Given I select a patient, then I see only that patient's claims.
- Given I select a [payment status](023-payment-statuses.md), then the claims list shows only that status and still respects my search. Totals cover all claims.
- Given the page is already running for the same folders, then starting it again opens the running page with a single-use launch code valid for 60 seconds and revokes the previous session.
- A visible tab clears revoked results on its next 10-second check. A hidden tab conceals results until it verifies the session on return.
- Given I lock the page or leave it idle for 15 minutes, then the displayed records are cleared and I must launch it again.
- Given I have no billing file, then I can attach a sample one to try the page, and nothing is saved.
- Given I want to see what a billing file looks like, then I can download the original synthetic sample. A modified or linked copy is unavailable.
- Given another computer or website, then it cannot read the results or add files.

## Not included

The page cannot remove a file after it is added. To start over, use `--rebuild` on the command line.

## Code

- `ui/server.py`, `ui/index.html`, `ui/app.js`, `ui/style.css`
- `etl/pipeline.py`, `etl/samples.py`, `sample_data/sample_billing_file.json`
- Tests: `tests/test_ui.py`
