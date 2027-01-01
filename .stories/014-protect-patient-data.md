# 014 Protect patient data

**Status** — Deferred. Workstation tools are implemented. Installation on the dedicated PC, site verification and privacy and security approval remain outstanding.

As a compliance owner, I want patient information kept out of Git and routine diagnostics, with access restricted to authorized operators and documented rules for every copy.

## Acceptance criteria

- Live folders default to a per-user location outside the checkout. The pipeline blocks known Git and OneDrive destinations. Custom runs require a separate input and output pair. Standalone report commands check storage and migration before taking locks. Legacy files stay in place for controlled migration.
- Only the reviewed synthetic files can populate tracked sample reports or the public sample download. Missing, changed or extra JSON inputs stop a sample rebuild without replacing existing results.
- The pipeline refuses symbolic links, hard links and special files before reading inputs, comparing archives or backing up reports.
- Newly uploaded files and generated reports have owner-only permissions on POSIX. Operators verify existing permissions and Windows ACLs before real use.
- Routine logs, CLI errors and unexpected browser errors omit patient values and private paths. Invalid arguments and database settings never echo supplied values. The patient query prints counts unless the operator spells out `--show-details`.
- Reading or adding results requires a valid browser session. The server binds to loopback and denies expired credentials. The page exchanges a single-use launch code within 60 seconds. Locking, relaunching or 15 minutes of inactivity ends the session. Background checks alone cannot extend access.
- Remote PostgreSQL connections and connections configured with `PGSERVICE` require server certificate and hostname verification.
- [Patient data handling rules](../PRIVACY.md) cover storage, roles, access reviews, approved retention schedules, holds, disposal and incident response. An archive age report counts numbered and unnumbered archives without deleting data, even with unusually large age thresholds.

## Deployment boundary

Use synthetic data until the organization documents its approvals, including encrypted storage, access auditing, retention periods and tested recovery. Those operational decisions cannot be made by repository tests.

## Dedicated Windows workstation

- Use the [operator runbook](../ops/RUNBOOK.md) to install a verified release side by side, validate the assigned account, NTFS permissions, event source and BitLocker, and run the synthetic acceptance drill.
- Show claim and rejection counts for both `preview` and `import`. Keep patient details, source names and paths out of terminal output.
- Record actions in the Windows Application log with an operator SID and dataset UUID. Stop on unavailable logging. Verify protected forwarding and independent file and database auditing at the site.
- Back up the two billing directories to a separate encrypted volume. Check file integrity, restore to a fresh directory and verify reports before considering cutover. Test PostgreSQL recovery separately if enabled.
- Close only after the named owners verify the actual controls and record their approval outside Git. Update this status and the index with the decision date and a non-sensitive reference. [Cloud evaluation](029-cloud-deployment.md) is separate.

## Code and checks

- `workstation.py`, `ops/`, `etl/audit.py`, `etl/backup.py`, `db/provision.sql`, `.github/workflows/tests.yml`
- `tests/test_workstation.py`, `tests/check_workstation.ps1`, `tests/test_backup.py`
- `etl/paths.py`, `etl/samples.py`, `etl/etl_merge_medical_billing.py`, `etl/run_files.py`, `etl/json_files.py`, `etl/diagnostics.py`, `etl/retention.py`, `main.py`
- `ui/server.py`, `ui/app.js`, `db/postgres_connection.py`, `db/setup_database.py`, `db/query_patients.py`, `db/load_claims.py`
- `tests/test_data_protection.py`, `tests/test_ui.py`, `tests/test_database.py`, `tests/test_consolidation.py`
