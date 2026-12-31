# Patient data handling rules

**Use synthetic data until the deployment is approved.** The repository supplies technical controls and operating rules. A privacy or compliance specialist and the responsible security owner must review the actual deployment before anyone imports patient information. Keep the signed decision in the organization's restricted records system.

Follow the [Windows workstation runbook](ops/RUNBOOK.md) for the release and local acceptance checks. Include file snapshots, manifests and restore drills in the retention schedule. The snapshot digest belongs in the restricted recovery record.

## Before the first import

The data owner must record these decisions for each deployment. An unresolved item blocks real imports.

| Decision | Required evidence |
|---|---|
| Purpose and scope | Responsible organization, permitted use, necessary fields, source systems, jurisdiction and applicable agreements |
| Storage | Approved device and volume, exact input and output locations, database, backups, encryption and key recovery owner |
| Access | Named users, roles, authorizer, provisioning and revocation process, access review date and audit location |
| Retention | For each copy below, the legal or business basis, start event, duration, hold procedure, disposal method and responsible person |
| Recovery and response | Tested restore, evidence of access logging, incident contact, escalation process and most recent exercise |
| Sign-off | Reviewer names, decision, date, remaining conditions and review date |

Review after material changes, staff changes or an incident. Use the organization's risk assessment to set review frequency. For US deployments, assess applicability of the [HHS Security Rule guidance](https://www.hhs.gov/hipaa/for-professionals/security/laws-regulations/index.html). No software test establishes compliance.

## Storage and migration

- Use an encrypted, managed device with a separate account for each authorized person. Require automatic screen lock. Keep all copies, temporary storage, database volumes and backups on approved encrypted storage. The application writes readable JSON and relies on the storage layer for encryption at rest.
- The default root is `%USERPROFILE%\.healthcare_billing_intermediary` on Windows or `~/.healthcare_billing_intermediary` on macOS and Linux. Its two subdirectories are `billing_input_files` and `billing_output_files`. Create the input directory before the first command-line import. Browser uploads create both directories as needed.
- To use another approved location, supply both `--input` and `--output`, including when starting `--ui`. Use a separate pair per organization or dataset. The same account's default directories are shared across project checkouts. Use regular files with no symbolic or hard links. The read-only retention report accepts `--input` alone.
- On Windows, verify effective NTFS permissions for both directories and existing files. Restrict access to the operator and required administrators or service accounts. On POSIX, use owner-only directories (0700) and files (0600). The app creates private directories and uploads, but a renamed input keeps its original permissions. Review inherited ACLs and existing files separately.
- Keep real records out of source control, sample folders, synchronizing drives, crash reports, screenshots, chat, tickets and email. The app checks for Git checkouts and OneDrive roots declared in the environment. It cannot detect every sync tool or permission issue. Git ignores are a backstop. Tracked files and forced adds bypass them.
- The sample rebuild and download verify SHA-256 fingerprints in `etl/samples.py` after normalizing CRLF to LF. If a check fails, inspect the files for unintended data and follow the exposure procedure when appropriate. Only update fingerprints after reviewing a deliberate change to synthetic fixtures.
- Use neutral filenames. Source names are retained in results and may appear on the authorized page. Treat rejected records, dates, codes, balances, identifiers, payment histories and derived reports as sensitive. Transaction entries retain source filenames even after a claim changes. Treat payment references as sensitive. Use neutral transaction references without patient names or account credentials. A generated ID does not anonymize a claim.

### Migration from the old project folders

1. Stop all billing processes. Inventory existing inputs, archives, reports, databases and synchronized copies. If data was exposed, follow the response procedure below.
2. Have the owner secure the new directories, take an approved backup and verify it. If the destination already has results, stop and reconcile the two datasets separately.
3. Transfer pending inputs, all numbered and unnumbered `.processed` archives and all four reports together. Preserve filenames, verify file counts and contents, and validate the new location with authorized staff. Leave the tracked `.gitkeep` placeholders in the checkout.
4. Retire old copies under the approved schedule, including sync history and trash. Default runs stop if legacy data remains. Use explicit approved directories during migration. The app does not copy or delete old files for you.

## Access and monitoring

- Grant billing operators only the assigned dataset. Limit administrative privileges to people maintaining the system. Give developers and test automation synthetic files only. Remove access promptly when the role ends. Never share OS or database accounts.
- The local page serves one workstation user. Launch it with `python main.py --ui`. The browser removes a single-use code from the URL fragment and exchanges it within 60 seconds for a separate session credential. The page keeps that credential in memory and sends it in an authorization header. Do not copy launch links or use a shared browser profile. Keep browser sync, third-party extensions, session recording and remote debugging away from billing sessions.
- Lock the page and workstation when stepping away. The page clears displayed data after 15 minutes of inactivity. Reloading requires another launch. Reopening the running page revokes the old session. Visible tabs check every 10 seconds. Hidden tabs conceal records until the session is verified again. Stop the server with Ctrl+C after use. A process running under the same account may be able to read files or browser memory. Do not expose the loopback server via a tunnel, proxy or shared desktop.
- For PostgreSQL use a dedicated schema, a separate setup role and least-privilege loader and reader roles. Store credentials outside the checkout in an approved secret store. Remote connections and connections using `PGSERVICE` require `verify-full` and a trusted CA. Verify the hostname and configure `PGSSLROOTCERT` as needed. See [PostgreSQL certificate verification](https://www.postgresql.org/docs/current/libpq-ssl.html). Protect local sockets and loopback connections with OS controls.
- The patient query prints counts by default. Only an authorized operator may use `--show-details` in a private terminal without transcript capture. Keep access and change audit records in protected OS and database logs. Record the actor, time, action, dataset and outcome without patient values or credentials. Verify this logging before deployment. Application progress counts cannot identify individual users.

## Retention and disposal

The data owner must assign a schedule to **each** category. Do not infer a universal retention period from HIPAA. [HHS explains the role of state law in medical record retention](https://www.hhs.gov/hipaa/for-professionals/faq/does-hipaa-require-covered-entities-to-keep-medical-records-for-any-period/index.html). Confirm the rules for billing records, contracts and applicable jurisdictions with the reviewer.

| Copy | Review and disposal rule |
|---|---|
| Pending files and original uploads | Reconcile the delivery and confirm the designated record copy before retiring duplicates. |
| Processed archives | Retain enough history for authorized recovery, corrections and required recordkeeping. Review age and holds before disposal. |
| Claims, rejections, reports and PostgreSQL | Review after correction or closure and at scheduled expiry. Reconcile database rows separately. A rebuild leaves database rows and archives in place. |
| Temporary files, exports and abandoned staging or backup folders | After a failed run, stop writers, verify recovery and review residual copies before approved cleanup. |
| Backups, snapshots, synced versions, trash and audit logs | Apply their approved expiry and holds. Ensure restores do not reintroduce records already due for disposal. |

Run `python main.py --retention-report 30` for an example review of processed files last modified at least 30 days ago. Optionally supply `--input FOLDER`. The number is an example threshold. Modification time can predate ingestion. The report returns counts only and never deletes anything.

At each review, check for litigation, audit, investigation and other holds. Suspend disposal of affected copies until the owner documents release. Record the decision, scope, operator, date, approved sanitization method and verification without patient details. Use the organization's storage-specific disposal procedure. Ordinary file deletion may leave recoverable data.

## Suspected exposure or loss

Stop imports and sharing, restrict access and notify the designated privacy and security contacts immediately. Preserve evidence and holds in restricted storage. Record the time, affected systems and scope without posting patient details. Have the response team assess access, revoke exposed credentials, contain downstream copies and decide notification obligations and deadlines. A Git revert or branch deletion alone cannot recall published data. Verify restoration and obtain approval before resuming.
