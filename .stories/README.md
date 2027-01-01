# User stories

**Project paused.** 30 stories are complete. Three have deferred work and none are in progress.

- [014](014-protect-patient-data.md) includes the dedicated Windows workstation tools. Deployment, on-device verification and approval remain deferred. Use synthetic data until the [privacy requirements](../PRIVACY.md) are met.
- [028](028-payment-reconciliation.md) needs a decision on reconciliation scope.
- [029](029-cloud-deployment.md) records the cloud evaluation, including GCP. No provider has been selected.

To check the current build without live data, follow the [test instructions](../README.md#run-the-tests) and run `python -I -B workstation.py self-test`. The self-test imports synthetic data, backs it up and verifies a restore in a temporary directory.

| Story | Status |
|---|---|
| [001 Consolidate provider files](001-consolidate-provider-files.md) | Done |
| [002 Reject invalid records](002-reject-invalid-records.md) | Done |
| [003 Keep the latest version of a claim](003-keep-latest-claim-version.md) | Done |
| [004 View claims by patient](004-view-claims-by-patient.md) | Done |
| [005 List patients from PostgreSQL](005-list-patients-from-postgres.md) | Done |
| [006 Survive a bad input file](006-survive-a-bad-input-file.md) | Done |
| [007 Catch amounts that do not add up](007-catch-amounts-that-do-not-add-up.md) | Done |
| [008 Carry claims over between runs](008-carry-claims-over-between-runs.md) | Done |
| [009 Track a claim across updates](009-track-claim-versions.md) | Done |
| [010 Flag claims with a rejected update](010-flag-claims-with-a-rejected-update.md) | Done |
| [011 Show balances in the patient view](011-show-balances-in-the-patient-view.md) | Done |
| [012 Check codes, statuses and dates](012-check-codes-statuses-and-dates.md) | Done |
| [013 Run with command line options](013-run-with-command-line-options.md) | Done |
| [014 Protect patient data](014-protect-patient-data.md) | Deferred · workstation tools implemented |
| [015 Load results into PostgreSQL](015-load-results-into-postgres.md) | Done |
| [016 Run the tests on every push](016-run-tests-on-github.md) | Done |
| [017 Summarize money owed](017-summarize-money-owed.md) | Done |
| [018 Use a page instead of files](018-use-a-page-instead-of-files.md) | Done |
| [019 Recover from a failed billing run](019-recover-from-a-failed-billing-run.md) | Done |
| [020 Keep claims and corrections distinct](020-keep-claims-and-corrections-distinct.md) | Done |
| [021 Check interrupted billing runs](021-check-interrupted-billing-runs.md) | Done |
| [022 Write-offs and adjustments](022-write-offs-and-adjustments.md) | Done |
| [023 Additional payment statuses](023-payment-statuses.md) | Done |
| [024 Refunds and overpayments](024-refunds-and-overpayments.md) | Done |
| [025 Payment history and transaction tracking](025-payment-history.md) | Done |
| [026 Payment dates and references](026-payment-dates-and-references.md) | Done |
| [027 Payment methods](027-payment-methods.md) | Done |
| [028 Payment reconciliation](028-payment-reconciliation.md) | Deferred |
| [029 Evaluate cloud deployment, including GCP](029-cloud-deployment.md) | Deferred |
| [030 Adversarial review and hardening](030-adversarial-review-and-hardening.md) | Done |
| [031 Protect claims from ID collisions and malformed input](031-claim-id-collisions.md) | Done |
| [032 Fix code review findings](032-code-review-fixes.md) | Done |
| [033 Simplify the reviewed code](033-simplify-reviewed-code.md) | Done |
