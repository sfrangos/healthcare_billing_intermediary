# Dedicated Windows billing workstation

Use one managed PC, one standard operator account and one dataset. Keep real records off developer machines and CI. Complete the [privacy review](../PRIVACY.md) before the first real import. The Windows launcher is the supported operator interface. Keep the browser on loopback.

## 1. Prepare the workstation

An administrator prepares these locations on local fixed NTFS volumes. The examples assume Windows PowerShell 5.1, an approved Python 3.14 installation and a trusted terminal. Use absolute paths outside source control and synchronization services. Replace the examples with approved locations.

| Location | Owner and allowed accounts |
|---|---|
| `C:\BillingReleases` with a separate subfolder per commit | SYSTEM or local Administrators owns all files. Grant both full control and the named operator Read & Execute only. |
| `C:\BillingData` with empty `input` and `output` folders | SYSTEM, local Administrators or the assigned operator owns each item. Administrator and SYSTEM full control, operator Modify. |
| `E:\BillingVault` on a separate encrypted volume | Same permissions as data. Also keep an independent protected copy outside the operator's control. |

Use direct inheritable permissions on each root and apply them to descendants. Remove broad inherited grants. The checker rejects other principals, deny rules, links, unknown owners and missing operator permissions. Review effective rights, parent directory protections, new file inheritance and group membership separately. Use a dedicated account without administrative membership. Protect the Python installation and scripts against operator modification.

1. Verify automatic screen lock, device management, trusted browser profile, system updates, encrypted temporary storage and backup key recovery. Check full [BitLocker protection](https://learn.microsoft.com/en-us/powershell/module/bitlocker/get-bitlockervolume) on every relevant volume. Monitor for suspension and configuration drift. Keep the vault on an independent device. A different drive letter alone cannot prove this.
2. Register the Application source once in elevated Windows PowerShell with `New-EventLog -LogName Application -Source BillingIntermediary`. Verify any existing source. Configure access controls, forwarding, retention and alerts for Windows Application, object access and optional PostgreSQL logs. Protect logs from operator editing and exclude patient values and secrets.
3. Get the operator's SID using `whoami /user` in their session. Generate a unique dataset ID with `[guid]::NewGuid()`. Store the following UTF-8 file at `C:\BillingReleases\site.json`, substituting both identifiers. Keep it administrator-controlled. Preserve the dataset ID across upgrades and disaster recovery.

```json
{
  "data": "C:\\BillingData",
  "vault": "E:\\BillingVault",
  "operator": "S-1-5-21-123-456-789-1001",
  "dataset": "04f5d5ad-d669-446d-8f82-b2f70428ba02"
}
```

## 2. Install or upgrade

Select a successful **Tests** run from the trusted main branch and record its full commit ID. Download and unpack its outer `billing-workstation-<commit>` artifact in an administrator-controlled staging directory. Obtain the installer and package SHA256 values independently from the approved run log. Protect the approval record. A checksum packaged with the archive alone cannot establish its authenticity.

Run the following from staging after supplying the full commit and both approved hashes. Stop if any check fails. Follow the organization's script signing policy for Windows PowerShell. Never disable script protections to run a release.

```powershell
$ErrorActionPreference = 'Stop'
$commit = Read-Host 'Approved full commit ID'
$installerHash = Read-Host 'Approved installer SHA256'
$packageHash = Read-Host 'Approved package SHA256'
if ((Get-FileHash .\install.py -Algorithm SHA256).Hash -ne $installerHash) { throw 'Installer mismatch' }
$py = 'C:\BillingRuntime\Scripts\python.exe'
& $py -I -B .\install.py ".\billing-$commit.zip" $packageHash C:\BillingReleases $commit
if ($LASTEXITCODE) { throw 'Installation failed' }
$app = "C:\BillingReleases\$commit\workstation.py"
& $py -I -B $app admin-check
if ($LASTEXITCODE) { throw 'Administrative checks failed' }
```

The example runtime is an administrator-managed virtual environment. The file-only application uses the standard library. For PostgreSQL install the pinned psycopg binary dependency in this runtime using an approved package source. Keep the previous runtime and release available. Installation checks the approved commit and digest and performs a synthetic import, backup and restore before publishing the version directory. It leaves the live dataset and existing shortcuts unchanged.

The elevated check inspects ownership, ACLs, fixed NTFS volumes, the registered event source and BitLocker status. Repeat before go-live, after material changes and at the agreed review interval. Ordinary launches check identity, permissions and event source. They do not query privileged BitLocker state. Stop if any result is missing or stale.

## 3. Acceptance drill and sign-off

Use a separate, empty synthetic site with its own configuration, dataset UUID and vault for the full rehearsal. Verify the final production configuration again before use. Never mix rehearsal claims with real records.

1. As the assigned standard operator, set `$py` and `$app` to the approved absolute paths in a fresh terminal. Run `& $py -I -B $app check` and `& $py -I -B $app self-test`. Confirm other accounts cannot access the folders.
2. In the rehearsal site, copy the packaged synthetic `sample_data\sample_billing_file.json` into `input`. Run `preview`, `import`, then `verify` using the same command prefix. Confirm four reports, a processed archive and expected counts. Preview and import read all pending JSON files. Check the exit status after every command.
3. Run `ui`, inspect the results and test lock, expiry and a synthetic upload. Stop the server with Ctrl+C before other operations. No tunnel, network bind or shared desktop is supported.
4. Verify forwarded Application events from `BillingIntermediary`, ID 1401, for successful and failing operations, result views and uploads. Confirm UTC time, actual operator SID, dataset UUID, action and outcome. Session polling and individual browser clicks are outside this log. Check independent file and database access auditing, including denied access. An unavailable start event blocks the action. If the final event fails, the action may already have committed. The page locks on audit failure. Stop the server, inspect the batch and restore logging before restarting. Give in-flight requests time to finish during shutdown.
5. Perform the restoration below. Test the separate database restoration if enabled. Record counts, elapsed recovery time, failures, remediation, release, rollback evidence and incident contacts. Exercise lost device and suspected disclosure procedures in PRIVACY.md.
6. Store evidence and the dated data owner, privacy and security decisions in restricted records. Include scope, agreements, approved users and locations, retention, legal holds, disposal, recovery objectives and next review. Resolve outstanding conditions before real processing. Point the approved operator shortcut at the verified release only after sign-off. For the first controlled batch, compare counts and balances against the authorized source and stop on unexplained differences.

## 4. Backup, restore and rollback

Stop the UI, writers and delivery service. Run `verify` on the last published batch. Before upgrades and on the approved schedule, run the following commands separately and check each exit code.

```powershell
& $py -I -B $app backup
# Record the snapshot ID and digest in the protected recovery register.
$id = Read-Host 'Snapshot UUID'
$digest = Read-Host 'Registered SHA256'
& $py -I -B $app restore --snapshot $id --digest $digest
```

Snapshots contain readable billing JSON. Encryption comes from the managed volumes. Preserve file names, content, timestamps and the manifest when replicating. The tool checks both directories, hashes files, checks the copied reports and last batch archives, and restores into a new `restore-<UUID>` folder under the data root. It requires an existing valid batch. Pending deliveries and older archives are copied without interpreting their contents. Validate them against source records. No snapshot includes the database, audit logs, site configuration or encryption keys. Protect and recover those separately.

For rollback, stop all writers and preserve the failed state, including locks and partial staging. Verify the recovery copy and reconcile deliveries since the snapshot. Have the owner authorize replacement of the two directories together during downtime. Keep the originals isolated until disposal is authorized. Restore the corresponding database if applicable. Select the prior compatible release and runtime, repeat both workstation checks and run `verify` before resuming. Never replay pending files or downgrade a schema blindly.

## 5. Optional PostgreSQL

Use a new dedicated database. As its administrator, confirm the target and run `psql -X -v ON_ERROR_STOP=1 -f db/provision.sql` from the release folder once. This creates the billing schema and three cluster-wide, non-login roles and removes public schema creation rights from PUBLIC in that database. For an existing database, back up first and review schema ownership, access and the applicable upgrades in the repository README with the DBA.

- Keep `billing_setup` for controlled schema maintenance. Grant `billing_loader` and `billing_reader` to separate named logins for their respective tasks. Restrict database connections and inherited permissions. Check the [schema search path](https://www.postgresql.org/docs/current/ddl-schemas.html).
- Use an approved secret store. Set PGHOST, PGUSER and PGDATABASE explicitly. Use a trusted CA and PGSSLMODE=verify-full for remote connections. The launcher selects the billing schema. Run `load` as loader and `count` as reader. Verify the target and counts before and after loading.
- Coordinate file and database backups with writers stopped. Have the DBA run `pg_dump -Fc` to a separate encrypted destination, register a SHA256 digest and protect role definitions. Verify the hash and use `pg_restore --exit-on-error` in an isolated empty database with the required roles. Check grants, claim and transaction counts, totals and recovery time. Keep dumps outside the application input and output directories.
