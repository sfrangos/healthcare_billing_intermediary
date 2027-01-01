# Healthcare Billing Intermediary

A Python pipeline that reads medical billing files from different providers, rejects invalid records, keeps the latest version of each claim, and groups the claims by patient.

**Project paused.** The dedicated Windows workstation tools are available for synthetic testing. Deployment and approval for real patient data are pending. See the [story index](.stories/README.md) for deferred work.

## What It Does

Each billing system sends JSON in its own schema. The pipeline converts them all to one set of fields and writes four files:

- `medical_billing_consolidated.json` has the latest valid version of every claim.
- `medical_billing_erroneous.json` has the rejected records and the reasons.
- `medical_billing_patient_view.json` has the claims and balances for each patient.
- `medical_billing_summary.json` has the money charged, paid and still owed for each payer and provider.

Use it to combine claim files from several providers, find records to send back for correction, look up what one patient owes, or see which payer owes the most. You can also load the claims into PostgreSQL.

### Dedicated Windows workstation

Use the [production runbook](ops/RUNBOOK.md) for installation, permissions, audit checks, backups, recovery and upgrades. The workstation release uses a separate launcher and an administrator-managed configuration. The quick start below is for development and synthetic evaluation.

### Quick start

You need Python 3.10 or newer. On Windows, double-click `open_billing_page.bat`. On any system, run this from the project folder:

```
python main.py --ui
```

A page opens in your browser. Use synthetic claims until the [patient data rules](PRIVACY.md) have been reviewed for your deployment. Drop your billing files on it to see the claims, what each patient and payer owes, and the rejected records. If you have no billing file handy, press **Attach sample billing file** to try the page with made-up claims. This saves nothing. Press **Download sample billing file** to see what a billing file looks like.

## How to Run

You need Python 3.10 or newer and Git. The pipeline itself uses only the standard library. The packages in `requirements.txt` are for the tests and the PostgreSQL scripts.

### 1. Get the code

```
git clone https://github.com/sfrangos/healthcare_billing_intermediary.git
cd healthcare_billing_intermediary
```

### 2. Create a virtual environment and install dependencies

Windows (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

macOS or Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Once the environment is active, `python` means the copy inside `.venv`. If PowerShell refuses to run the activate script, run `Set-ExecutionPolicy -Scope Process RemoteSigned` in the same window and try again.

### 3. Open the page

```
python main.py --ui
```

The default billing folders live under `%USERPROFILE%\.healthcare_billing_intermediary` on Windows or `~/.healthcare_billing_intermediary` on macOS and Linux. Older installations should follow the [migration steps](PRIVACY.md#migration-from-the-old-project-folders).

Drop files on the page or choose them. It adds their claims to the earlier ones, saves the results in `billing_output_files/`, and keeps a `.processed` copy of each file in `billing_input_files/`. If one file cannot be read, none of the files you added together are kept. Lists show up to 200 rows per page. Use **Previous** and **Next** to browse the rest. Search checks all pages.

The page runs on your computer and does not answer other computers. It loads nothing from the internet. To stop it, press Ctrl+C in the window that started it, or close that window. Use **Lock page** before stepping away. After a lock, refresh or 15 minutes of inactivity, launch the page again to get a fresh session.

The rest of this section covers the command line, which does the same work without the page.

### 4. Try the sample data

```
python main.py --sample
```

This reads the files in `sample_data/input/` and writes the results to `sample_data/output/`. The log ends with 87 consolidated records, 15 erroneous records and 75 patients. The claims include 49 payment history entries.

The sample run checks the six bundled JSON inputs before publishing results. Extra, missing or changed files stop the run. The page also verifies its sample before serving it. See [the sample handling rules](PRIVACY.md#storage-and-migration) before changing a fixture.

### 5. Run your own files

1. Read [Patient data](#patient-data) first if the files hold real claims.
2. Create `billing_input_files/` under the default root above with private permissions, then place your `.json` files there. Each must use one of the [supported schemas](#supported-input-schemas).
3. Name the files so that newer ones sort last, for example with a date like `claims_20260219.json`. Files load in name order, and the last version of a claim wins.
4. Preview the counts without changing anything: `python main.py --dry-run`
5. Run it: `python main.py`
6. Check `medical_billing_erroneous.json` in `billing_output_files/` for rejected records.

### 6. Add more files later

Put the new files in `billing_input_files/` and run `python main.py` again. New claims are added to the earlier ones, and updates replace the older version of the same claim.

The pipeline adds `.processed` to the name of each input file it reads, so the next run skips it. If a different file already has that name, it adds a number too, such as `claims.json.1.processed`.

If an input file is malformed or has an unknown schema, the run stops and reports the file's position in sorted order. Nothing is changed, so fix or remove that file and run again.

The pipeline stages all four outputs and keeps backups while it archives the inputs. If a write or rename fails, the pipeline rolls back the batch. A second run that needs the same writable folders stops until the first finishes.

To start over, remove the `.processed` suffix from every file you want included and run `python main.py --rebuild`. **This replaces all earlier results with the claims in those files.**

### Options

For custom folders, supply both `--input` and `--output`, including with `--ui`. Only the read-only retention report accepts `--input` alone.

| Option | What it does |
|---|---|
| `--ui` | Opens the page in your browser. |
| `--sample` | Runs on the made-up claims in `sample_data/`. |
| `--dry-run` | Shows the counts without changing any file. |
| `--check-recovery` | Checks the last published batch and reports signs of interruption without changing files. |
| `--retention-report DAYS` | Counts processed archives by modification age. Accepts `--input` and never deletes files. |
| `--input FOLDER` | Reads `.json` files from another folder. |
| `--output FOLDER` | Writes the results to another folder. |
| `--rebuild` | Ignores earlier results and starts over. |
| `--help` | Lists the options. |

### Run one step

Consolidate the billing data only:

```
python -m etl.etl_merge_medical_billing
```

Build the patient view or the summary from an existing consolidated file:

```
python -m etl.build_patient_claims_view
python -m etl.build_billing_summary
```

### Call it from Python

Run this from the project folder. It reads only the files you name, and writes the results to a folder of your choice:

```python
from pathlib import Path

from etl.build_patient_claims_view import build_patient_view
from etl.etl_merge_medical_billing import build_consolidated

root = Path.home() / ".healthcare_billing_intermediary"
reports = root / "reports"
consolidated = build_consolidated(
    input_folder=root / "billing_input_files",
    output_folder=reports,
    input_files=["claims_20260219.json"],
)
build_patient_view(consolidated, reports / "patients.json")
```

The files are still renamed to `.processed`. Pass `keep_input=True` to leave them as they are. Keep custom billing directories outside Git checkouts and synchronized storage.

### Run the tests

```
python -m pytest
```

GitHub runs them on every push and pull request, on Python 3.10 and 3.14. The database tests are skipped unless `BILLING_TEST_DB` is set to `1` and the [connection settings](#postgresql) point at a PostgreSQL server. They work in a temporary schema and remove it afterwards.

### Check an interrupted run

1. Stop the page and other writers. If a run may still be active, wait for it to finish. Preserve the input and output folders together on approved storage.
2. Run `python main.py --check-recovery`. For custom locations, use the same `--input` and `--output` pair as the interrupted run.
3. Review the counts of pending files, archives, locks, staging directories, backups and temporary files. A lock alone cannot tell you whether a process is still running. Keep recovery artifacts until you have verified the batch.
4. If claims or rejections are damaged, verify or restore a matched pair from an approved backup. Check pending deliveries against the last batch and its archives before retrying.
5. Once all writers have stopped and the ledger and archives are verified, remove only confirmed abandoned empty `.billing-lock` directories. Preserve the backup until recovery is complete.
6. If a derived report is stale in the default dataset, use the [patient view and summary commands](#run-one-step). These commands always target the default output directory. For a custom dataset, restore the matching reports from the same approved backup or have the operator run `etl.pipeline.build_reports(Path(...))` with the verified custom output directory and no writers active.
7. Review leftover copies under the [retention rules](PRIVACY.md#retention-and-disposal). Repeat the check before resuming.

The command takes no lock and changes no billing files. It checks the ledger pair and batch counts, looks for nonempty archives named by the last run and compares both derived reports with fresh calculations. It does not read pending deliveries or archive contents, verify PostgreSQL or guarantee an atomic snapshot. A replay decision still requires operator review.

Exit code `0` means all checks passed. Code `1` means review is needed or inspection could not finish, including when there is no completed batch. Code `2` means invalid options. A consolidation-only run, deliberately retired archives or a Python run with `keep_input=True` can require review even without a crash.

### If something goes wrong

| Message | What to do |
|---|---|
| `No JSON input files found` | The input folder is empty or every file is already processed. Add new files, or use `--sample`. |
| `Malformed JSON in input file ...` | Check the indicated file for invalid JSON, duplicate keys or non-UTF-8 text. Fix or remove it. |
| `Unsupported schema in input file ...` | The indicated file has neither `billing_entries` nor `claims_payload` at the top level. |
| `Multiple schemas in input file ...` | Split the two lists into separate files, one per schema. |
| `Unexpected structure in input file ...` | Check that the claims are a list of objects and that the provider, if supplied, is an object. Values nested more than about 50 levels deep are also refused. |
| `Another billing run is using ...` | Wait for the active run to finish. After a shutdown, [check the interrupted run](#check-an-interrupted-run). |
| `Cannot add to the earlier results ...` | The named file in `billing_output_files/` is damaged. Restore it from a backup, or start over with `--rebuild`. |
| `Permission denied` or `Access is denied` | An input or output file is open in another program. Close it and run again. |
| `Python was not found` on Windows | Use `py` instead of `python`, or turn off the `python.exe` alias in Settings > Apps > Advanced app settings > App execution aliases. |

## What It Produces

Every run updates four files in `billing_output_files/`.

### medical_billing_consolidated.json

The latest valid version of every claim, from this run and earlier ones. `etl_summary` has the counts for the run and for each input file. `consolidated_billing_entries` has the claims, with the [fields listed below](#canonical-record-fields). Shortened example:

```json
{
  "etl_summary": {
    "target_schema_version": "3.5",
    "total_transactions": 49,
    "total_records_loaded": 87,
    "replacements_applied": 24,
    "erroneous_records_filtered": 15
  },
  "consolidated_billing_entries": [
    {
      "internal_billing_id": "mbid_3cb954b291d20e3c7d7e",
      "record_version": 2,
      "has_rejected_update": false,
      "claim_lifecycle_id": "CLM-LIFE-NPI-1376592048-RMG-0001",
      "patient_name": "James Carter",
      "charge_amount": 165.0,
      "adjustment_amount": 0,
      "write_off_amount": 0,
      "insurance_paid": 78.0,
      "patient_paid": 22.5,
      "insurance_refund": 0,
      "patient_refund": 0,
      "remaining_balance": 64.5,
      "payment_status": "Pending"
    }
  ]
}
```

### medical_billing_erroneous.json

The rejected records. A record stays here until a valid version of the claim arrives. Each has its source file, its IDs, every reason it was rejected, and the full record. Shortened example:

```json
{
  "total_erroneous_records": 15,
  "erroneous_records": [
    {
      "source_file": "medical_billing_entries_NPI-1376592048_20260219_050500.json",
      "record_id": "RMG-0099",
      "errors": ["Missing required patient identifier (patient_id/member_id)."]
    }
  ]
}
```

### medical_billing_patient_view.json

One entry per patient, sorted by name, with that patient's claims sorted by service date. Shortened example:

```json
{
  "total_patients": 75,
  "total_claims": 87,
  "patients": [
    {
      "patient_id": "PT-1020",
      "patient_name": "Abigail Perez",
      "total_claims": 1,
      "total_charged": 220.0,
      "total_adjustments": 0.0,
      "total_write_offs": 0.0,
      "total_net_charged": 220.0,
      "total_paid": 0.0,
      "total_refunded": 0.0,
      "total_net_paid": 0.0,
      "total_credits": 0.0,
      "total_remaining": 220.0,
      "claims": [
        {
          "claim_id": "RMG-0020",
          "service_date": "2026-01-12",
          "service_description": "Psychotherapy 45 minutes",
          "claim_status": "Pending",
          "charge_amount": 220.0,
          "remaining_balance": 220.0
        }
      ]
    }
  ]
}
```

### medical_billing_summary.json

Totals for all claims, for each payer and for each provider, with the most money owed first. Providers without IDs are grouped by name. Shortened example:

```json
{
  "totals": {
    "claims": 87,
    "charged": 21102.0,
    "adjustments": 0.0,
    "write_offs": 0.0,
    "net_charged": 21102.0,
    "paid": 3766.25,
    "refunded": 0.0,
    "net_paid": 3766.25,
    "credits": 0.0,
    "remaining": 17335.75
  },
  "by_payer": [
    {
      "insurance_provider": "UnitedHealthcare",
      "claims": 17,
      "charged": 5001.0,
      "adjustments": 0.0,
      "write_offs": 0.0,
      "net_charged": 5001.0,
      "paid": 948.75,
      "refunded": 0.0,
      "net_paid": 948.75,
      "credits": 0.0,
      "remaining": 4052.25
    }
  ]
}
```

`remaining` is the whole open balance, which can include the patient's share.

## Patient Data

Read [Patient data handling rules](PRIVACY.md) before importing records. The pipeline keeps live files outside the checkout and rejects recognized Git and OneDrive locations. Git ignores new JSON copies even in the sample input and output directories. Changes to tracked files remain visible to Git.

Files contain identifiable details in readable form. Use approved encrypted storage, restrict OS and database access, and document retention and disposal before any real import. The application does not provide disk encryption or enforce a legal retention period.

## Known Gaps

- Codes are checked for format, not looked up in the official code lists.
- Deployment-specific access, encryption, auditing and retention still require approval ([014](.stories/014-protect-patient-data.md)).

The [stories list](.stories/README.md) shows what is built.

## Project Structure

```
healthcare_billing_intermediary/
├── main.py                              Command line entry point
├── workstation.py                       Dedicated Windows workstation entry point
├── open_billing_page.bat                Opens the page on Windows
├── requirements.txt                     Packages for the tests and database scripts
├── ops/                                 Windows workstation release and check scripts
│   ├── Check.ps1                        Identity, NTFS, event log and BitLocker checks
│   ├── Policy.ps1                       ACL, identity and encryption policy helpers
│   ├── RUNBOOK.md                       Workstation deployment and recovery runbook
│   ├── install.py                       Verified side-by-side release installer
│   └── package.py                       Reproducible runtime archive packager
├── ui/                                  The page
│   ├── server.py                        Local web server
│   ├── index.html
│   ├── app.js
│   └── style.css
├── etl/                                 The pipeline
│   ├── pipeline.py                      Runs every step in order
│   ├── etl_merge_medical_billing.py     Reads the files and writes the consolidated claims
│   ├── billing_normalizers.py           Converts each schema to the common fields
│   ├── billing_validators.py            Validation rules
│   ├── claim_ledger.py                  Claim IDs, versions and rejected records
│   ├── payment_history.py               Payment and refund changes across accepted versions
│   ├── build_patient_claims_view.py     Patient view
│   ├── build_billing_summary.py         Totals by payer and provider
│   ├── json_files.py                    Reads and writes the output files
│   ├── run_files.py                     Folder locks, upload cleanup and output backups
│   ├── samples.py                       Verifies synthetic sample files
│   ├── diagnostics.py                   Redacts command-line errors
│   ├── audit.py                         Windows Application event log helper
│   ├── backup.py                        Verified offline snapshot backup and restore
│   ├── recovery.py                      Checks a published batch without changing files
│   ├── retention.py                     Counts processed archives by age
│   ├── money.py                         Adds up amounts
│   └── paths.py                         Folder and file names
├── db/                                  PostgreSQL scripts
│   ├── schema.sql                       Table definitions
│   ├── provision.sql                    Optional least-privilege schema and roles
│   ├── upgrade_022.sql                  Adds adjustments and write-offs to existing tables
│   ├── upgrade_024.sql                  Adds refunds to existing tables
│   ├── upgrade_025.sql                  Creates payment transactions and opening balances
│   ├── upgrade_026.sql                  Adds transaction dates and references
│   ├── upgrade_027.sql                  Adds payment and refund methods
│   ├── setup_database.py                Creates the tables
│   ├── load_claims.py                   Loads the consolidated claims
│   ├── query_patients.py                Counts patients or displays details on request
│   └── postgres_connection.py           Connection settings
├── tests/                               Tests
├── .github/workflows/tests.yml          Runs the tests on GitHub
├── .stories/                            User stories and acceptance criteria
├── sample_data/                         Made-up claims, their results and the page's sample file
├── PRIVACY.md                           Storage, access, retention and incident response
├── billing_input_files/                 Legacy placeholder, ignored by Git
└── billing_output_files/                Legacy placeholder, ignored by Git
```

## Supported Input Schemas

The pipeline accepts exactly one recognized list of claims per file. Duplicate JSON keys are rejected.

| | `schema_rmg` | `schema_svp` |
|---|---|---|
| Provider object | `provider` | `provider_profile` |
| List of claims | `billing_entries` | `claims_payload` |
| Provider ID | `provider_id` | `provider_uid` |
| Provider name | `name` | `medical_group_name` |
| Provider type | `type` | `facility_type` |
| Provider address | `address` | `mailing_address` |
| Provider phone | `phone` | `contact_number` |
| Record ID | `entry_id` | `claim_entry_id` |
| Tracking ID | `claim_lifecycle_id` | `claim_tracking_id` |
| Patient ID | `patient_id` | `member_id` |
| Patient name | `patient_name` | `member_full_name` |
| Date of birth | `date_of_birth` | `dob` |
| Service date | `service_date` | `visit_on` |
| Department | `department` | `clinic_area` |
| Service | `service_description` | `service_item_desc` |
| CPT code | `cpt_code` | `proc_code_cpt` |
| ICD-10 code | `icd10_code` | `dx_code_icd10` |
| Payer | `insurance_provider` | `payer_name` |
| Amount billed | `charge_amount` | `billed_amt` |
| Signed adjustment | `adjustment_amount` | `adjustment_amt` |
| Write-off | `write_off_amount` | `write_off_amt` |
| Insurer owes | `insurance_due` | `insurer_due_amt` |
| Patient owes | `patient_responsibility` | `member_due_amt` |
| Insurer paid | `insurance_paid` | `insurer_paid_amt` |
| Patient paid | `patient_paid` | `member_paid_amt` |
| Insurer refund | `insurance_refund` | `insurer_refund_amt` |
| Patient refund | `patient_refund` | `member_refund_amt` |
| Balance left | `remaining_balance` | `open_balance_amt` |
| Status | `payment_status` | `claim_state` |

See [payment dates and references](#payment-dates-and-references) and [payment methods](#payment-methods) for the optional transaction fields.

A complete `schema_rmg` file with one claim:

```json
{
  "provider": {
    "provider_id": "NPI-1376592048",
    "name": "Riverview Medical Group"
  },
  "billing_entries": [
    {
      "entry_id": "RMG-0001",
      "claim_lifecycle_id": "CLM-0001",
      "patient_id": "PT-1001",
      "patient_name": "James Carter",
      "date_of_birth": "1984-03-12",
      "service_date": "2026-01-03",
      "cpt_code": "99213",
      "icd10_code": "I10",
      "charge_amount": 165.0,
      "adjustment_amount": -5.0,
      "write_off_amount": 10.0,
      "insurance_due": 105.0,
      "patient_responsibility": 45.0,
      "insurance_paid": 0.0,
      "patient_paid": 0.0,
      "insurance_refund": 0,
      "patient_refund": 0,
      "remaining_balance": 150.0,
      "payment_status": "Pending"
    }
  ]
}
```

Omitted adjustments, write-offs and refunds default to zero. Other missing fields are written as `null`. The [validation rules](#validation-rules) say which ones are required.

### Write-offs and adjustments

Each delivery is a complete snapshot. Supply cumulative amounts for the claim. A positive adjustment increases the charge, a negative one reduces it, and a write-off always reduces it. Omission resets either amount to zero on a later version. A rejected update leaves the previous amounts in effect.

For example, the $165 charge above has a −$5 adjustment and a $10 write-off. Its net charge is $150. The insurer owes $105 and the patient owes $45 before payments. If the insurer pays $80 and the patient pays $20, the balance is $50.

Schema 3.1 adds both amounts to consolidated claims. Patient reports show `net_charge` per claim and `total_adjustments`, `total_write_offs` and `total_net_charged` per patient. Summary groups show `adjustments`, `write_offs` and `net_charged`. The `paid` totals include only payments. Older 3.0 files remain readable. If a total is too large to preserve every cent as a JSON number, the run stops before publishing its reports.

A payment made before a write-off can leave a credit. The page labels negative balances as credits and hides the payment bar when the split cannot represent the net charge.

### Refunds and overpayments

Keep payments at their gross amounts. Send cumulative refunds to each party on every snapshot. Omitting a refund resets it to zero. The pipeline records refunds reported by providers and does not transfer money.

Either party may pay more than its share. Each refund is limited to the excess paid by that party. The two refunds together cannot exceed the amount paid above the net charge. For example, on a $175 claim split $130/$45, an insurer payment of $150 and a patient payment of $30 leave $5 refundable to the insurer. Returning $3 leaves a $2 credit. Returning the full $5 leaves a zero balance.

Schema 3.2 adds both refunds to consolidated claims. Older 3.0 and 3.1 files default to zero refunds. The patient view includes each claim's refunds, `net_paid` and `credit`. The summary keeps `paid` as gross payments and adds `refunded`, `net_paid` and `credits`. Patient totals use the same names prefixed with `total_`. Credits sum the positive excess of net payments over net charges on each claim, so a debt on one claim cannot hide a credit on another. The page hides the payment bar while any claim has a credit.

### Payment history and transaction tracking

Schema 3.3 adds `payment_history` to each claim in the consolidated file and patient view. The batch count `total_transactions` includes carried-over entries. Providers keep sending the same cumulative amounts. The pipeline derives history from **accepted snapshots**. Multiple real payments between deliveries appear as one change per payer and kind. A provider may supply a date and a reference for each change.

| Change | Signed cash change |
|---|---|
| Insurer or patient payment increases | Positive |
| Payment decreases | Negative correction |
| Refund increases | Negative |
| Refund decreases | Positive correction |

Each nonzero amount on the first accepted snapshot is an opening balance. Older 3.0 through 3.2 claims open at their last known version. Later versions record changes only. An example entry from the bundled data follows.

```json
{
  "record_version": 2,
  "payer": "Insurer",
  "kind": "Payment",
  "amount": 78.0,
  "opening_balance": false,
  "source_file": "medical_billing_entries_NPI-1376592048_20260219_041831.json",
  "payment_method": null,
  "transaction_date": null,
  "reference": null,
  "transaction_id": "txn_263f5625c49580c4e3f20ca1"
}
```

The transaction ID is derived from the billing ID, version, payer, kind, signed cents, opening flag and source filename. Repeating an unchanged snapshot keeps the original ID and filename. Rejected updates and changes to status alone leave history untouched. Summing signed entries gives the current net paid. The ledger also verifies payments and refunds separately for each payer.

Select a claim’s **History** count or open **Transactions** to search by ID, claim, patient or file. The page uses the current patient and claim labels. Billing IDs distinguish reused record numbers. A rebuild recreates history from the supplied files only. Preserve the complete ordered inputs and their names to reproduce the same IDs.

### Payment dates and references

Each row can include any of the following fields. Use a JSON string for a reference so leading zeros survive. Dates must be real calendar dates in `YYYY-MM-DD` form on or before today. Prepayments can precede the service date. References can contain printable text, including punctuation, and cannot be blank. Avoid patient information in references.

| Detail | RMG | SVP |
|---|---|---|
| Insurer payment date | `insurance_payment_date` | `insurer_payment_date` |
| Insurer payment reference | `insurance_payment_reference` | `insurer_payment_reference` |
| Patient payment date | `patient_payment_date` | `member_payment_date` |
| Patient payment reference | `patient_payment_reference` | `member_payment_reference` |
| Insurer refund date | `insurance_refund_date` | `insurer_refund_date` |
| Insurer refund reference | `insurance_refund_reference` | `insurer_refund_reference` |
| Patient refund date | `patient_refund_date` | `member_refund_date` |
| Patient refund reference | `patient_refund_reference` | `member_refund_reference` |

A cash change gets its own details. For example, a patient payment increasing from $20 to $30 with reference `00042` attaches that reference to the $10 increase. With no change in the cumulative amount, the supplied fields correct only the latest matching entry in claim version order. Its transaction ID, original version and source file remain unchanged. The claim version advances once when a correction changes a value.

Omitted or null fields leave a correction’s other details unchanged. On a new transaction they mean unknown. Invalid details or details without a matching payment or refund reject the whole update. References may repeat. They do not identify transactions.

Schema 3.4 stores `transaction_date` and `reference` inside each history entry. Earlier files read with unknown details. Use **Transactions** to search either field across claims, or select a claim’s **History** count to search just that claim.

### Payment methods

Supply a method separately for each payment and refund. Use only a method label. Keep account numbers, card numbers and credentials out of billing files.

| Transaction | RMG | SVP |
|---|---|---|
| Insurer payment | `insurance_payment_method` | `insurer_payment_method` |
| Patient payment | `patient_payment_method` | `member_payment_method` |
| Insurer refund | `insurance_refund_method` | `insurer_refund_method` |
| Patient refund | `patient_refund_method` | `member_refund_method` |

Accepted labels are **Cash**, **Check**, **Credit Card**, **Debit Card**, **ACH**, **EFT**, **Wire Transfer**, **Digital Wallet** and **Other**. Input ignores capitalization and surrounding spaces. Use Other for a known method outside this list. Omit the field or send null when the method is unknown.

New transactions never inherit a prior method. If the amount is unchanged, supplying a method corrects the latest entry for that payer and kind. Omitting the method or sending null preserves any existing value. Correcting a method alone leaves the transaction ID, original version, source, dates, references and totals unchanged. Unsupported values and unmatched methods reject the update.

Schema 3.5 adds `payment_method` to each history entry. Earlier reports read with null methods. In **Transactions**, select a method for exact matches, **Missing** for entries without a method or **All methods** to clear the filter. The filter works with search and single-claim histories. The totals above the table cover all claims.

## Canonical Record Fields

Every consolidated claim has these fields:

| Field | Description |
|---|---|
| `source_file` | Name of the input file the record came from |
| `source_schema` | `schema_rmg` or `schema_svp` |
| `load_order` | Sequence number of the input file (1-based) |
| `provider_id` | NPI or provider identifier |
| `provider_name` | Provider / medical group name |
| `provider_type` | Facility or provider type |
| `provider_address` | Mailing address |
| `provider_phone` | Contact phone number |
| `record_id` | Native record ID from the source system |
| `claim_lifecycle_id` | Lifecycle tracking ID (RMG schema) |
| `claim_tracking_id` | Tracking ID (SVP schema) |
| `patient_id` | Patient / member identifier |
| `patient_name` | Full name |
| `date_of_birth` | Date of birth (YYYY-MM-DD) |
| `service_date` | Date of service (YYYY-MM-DD) |
| `department` | Department or clinic area |
| `service_description` | Description of the service rendered |
| `cpt_code` | CPT procedure code |
| `icd10_code` | ICD-10 diagnosis code |
| `insurance_provider` | Payer / insurance company name |
| `charge_amount` | Gross amount billed |
| `adjustment_amount` | Signed cumulative adjustment |
| `write_off_amount` | Nonnegative cumulative write-off |
| `insurance_due` | Amount the insurer owes |
| `patient_responsibility` | Amount the patient owes |
| `insurance_paid` | Amount the insurer has paid |
| `patient_paid` | Amount the patient has paid |
| `insurance_refund` | Cumulative amount returned to the insurer |
| `patient_refund` | Cumulative amount returned to the patient |
| `remaining_balance` | Outstanding balance |
| `payment_status` | [Payment status](#payment-statuses) supplied by the provider |
| `internal_billing_id` | Permanent ID for the claim. It stays the same when the claim is updated. |
| `source_native_id_field` | Name of the ID field in the source schema |
| `source_native_id` | Value of the native ID |
| `record_version` | 1 for a new claim, plus 1 for each change |
| `payment_history` | Ordered [opening balances and signed transactions](#payment-history-and-transaction-tracking) |
| `has_rejected_update` | `true` if the provider's latest update was rejected, so the claim may be out of date |

## Validation Rules

Every normalized record is checked against these rules before it enters the consolidated output. Records that fail any check are routed to the erroneous output file.

- `patient_id` is required.
- `claim_lifecycle_id` is required for RMG records; `claim_tracking_id` is required for SVP records.
- IDs and `patient_name` must be text or a number. Required IDs cannot be blank. Numeric zero is valid. Send long identifiers as strings to preserve every digit in a browser.
- Text cannot contain NUL characters or unpaired Unicode surrogates.
- A claim ID cannot already belong to [another provider](#deduplication).
- `date_of_birth` and `service_date` must be valid dates in YYYY-MM-DD format.
- `service_date` must not be in the future or before `date_of_birth`.
- `cpt_code` must look like a CPT or HCPCS code, such as `99213`, `0001F` or `J1100`.
- `icd10_code` must look like an ICD-10 code, such as `I10` or `E78.5`.
- The [payment status](#payment-statuses) must agree with the payments and balance.
- All financial fields (`charge_amount`, `adjustment_amount`, `write_off_amount`, `insurance_due`, `patient_responsibility`, `insurance_paid`, `patient_paid`, `insurance_refund`, `patient_refund`, `remaining_balance`) must be finite numbers with at most ten digits before the decimal point and two after it, matching the PostgreSQL columns.
- `charge_amount`, `write_off_amount`, `insurance_due`, `patient_responsibility`, `insurance_paid`, `patient_paid`, `insurance_refund` and `patient_refund` must not be negative.
- The [refund limits](#refunds-and-overpayments) apply exactly, down to the cent.
- Net charge is `charge_amount` plus `adjustment_amount` minus `write_off_amount`. It must be nonnegative.
- `insurance_due` plus `patient_responsibility` must equal the net charge, within one cent.
- Net charge minus payments plus refunds must equal `remaining_balance` exactly for claims with refunds. Otherwise the one-cent tolerance applies.

### Payment statuses

Use `payment_status` in RMG and `claim_state` in SVP. Each claim needs one of these labels. Capitalization and surrounding whitespace are ignored. The pipeline standardizes the spelling on accepted claims and keeps the provider's choice when more than one label fits.

| Status | When to use it |
|---|---|
| Pending | The claim is still pending. Existing files may include payments or a settled balance. |
| Complete | The balance is zero or a credit. |
| Unpaid | No payments have arrived and both the net charge and balance are positive. |
| Partially Paid | Payments cover some of the net charge and the balance is positive. |
| Paid | Payments exactly cover a positive net charge and the balance is zero. |
| Written Off | A positive write-off leaves a zero balance. Payments equal the resulting net charge, which can be zero. |
| Overpaid | Payments exceed the net charge and the balance is negative. |

For these statuses, payments are the sum of insurer and patient payments less refunds. A write-off reduces the net charge. For example, a $175 claim with $130 paid and $45 still owed is **Partially Paid**. If the provider writes off the remaining $45, updates the responsibility split and reports a zero balance, **Written Off** applies. If payments exceed the net charge by $5, **Overpaid** requires a credit balance.

The five new labels must agree with both the payment calculation and the reported balance, even if those values are within one cent. A status change alone can create a new version. Changing only capitalization or surrounding whitespace leaves the version unchanged. An invalid update goes to Rejected and the previous claim stays in the totals.

On the Claims tab, use **All statuses** to choose an exact label. Selecting Paid excludes Unpaid, Partially Paid and Overpaid. Search narrows the filtered list. The totals above the list still cover all claims.

## Deduplication

When the same claim arrives again, in the same run or a later one, the pipeline keeps the version it read last. It matches claims on `claim_lifecycle_id` (RMG) or `claim_tracking_id` (SVP). For rejected records without a usable tracking ID, the pipeline can match a unique claim by schema, provider ID and record ID. Missing or ambiguous record IDs leave the rejection listed for review.

Claim IDs should be unique across providers that share a schema. If a second provider sends an ID that is already in use, its record goes to Rejected and the first provider's claim is unchanged. Resend the record with a distinct claim ID. The rejection clears if the record and patient IDs are unchanged and no other claim uses that record ID. Changing the provider ID on an existing claim is refused for the same reason, so correct it in the source files and use `--rebuild`. Spacing and capitalization in provider IDs are ignored. Records without a provider ID cannot be checked.

A claim that arrives again with no changes keeps its version number. Files are not compared by date, so processing an old file again puts its older version back.

If an update is rejected, the older valid version stays and `has_rejected_update` becomes `true`. The next valid version clears it.

## Adding a New Schema

1. Create a new class in `billing_normalizers.py` that extends `BaseClaimNormalizer`.
2. Set `source_schema` to a unique name (e.g. `"schema_xyz"`).
3. Set `entries_key` and `provider_key` to the top-level keys for the claims list and provider object.
4. Implement `normalize_rows()` to map source fields to the canonical fields listed above.
5. Add an instance to the `DEFAULT_NORMALIZER_REGISTRY` list.
6. If the new schema has a unique tracking ID field, update the validator in `billing_validators.py` and `claim_key` in `claim_ledger.py`.
7. Update `_enrich_row` in `etl_merge_medical_billing.py` with the name of the schema's record ID field.

## PostgreSQL

This part is optional. Install the packages in `requirements.txt`, then set these environment variables for your server:

| Variable | Default |
|---|---|
| `PGHOST` | `localhost` |
| `PGPORT` | `5432` |
| `PGDATABASE` | `postgres` |
| `PGUSER` | `postgres` |
| `PGPASSWORD` | *(empty)* |
| `PGSSLMODE` | `verify-full` required for remote servers and when using `PGSERVICE` |

1. Check the connection:

   ```
   python -m db.postgres_connection
   ```

2. For a new database, create the `patients`, `claims` and `payment_transactions` tables once.

   ```
   python -m db.setup_database
   ```

   **Existing databases** need each missing upgrade once. Before the next load, back up the database, stop loaders and verify the database and schema search path. Use the setup role to apply the scripts in order. These upgrades preserve existing claims. Skip them for a new database.

   - If adjustment and write-off columns are missing, run `psql -v ON_ERROR_STOP=1 -f db/upgrade_022.sql`.
   - If refund columns are missing, run `psql -v ON_ERROR_STOP=1 -f db/upgrade_024.sql`.
   - If `payment_transactions` is missing, run `psql -v ON_ERROR_STOP=1 -f db/upgrade_025.sql`. This creates opening entries from current payments and refunds. The loader needs access to insert and delete transactions for the claims it loads.
   - If the transaction date and reference columns are missing, run `psql -v ON_ERROR_STOP=1 -f db/upgrade_026.sql`. Existing rows retain their IDs and both details start as null.
   - If `payment_method` is missing, run `psql -v ON_ERROR_STOP=1 -f db/upgrade_027.sql`. Existing transactions start with a null method.

3. Load the claims after each run. Add a file name to load another consolidated file, such as `sample_data/output/medical_billing_consolidated.json`:

   ```
   python -m db.load_claims
   ```

Loading adds new claims and updates existing ones. It replaces the transaction rows for those claims in the same database transaction. Loading an older file or a partial rebuild can replace a longer history, so use the current consolidated file. If an update moves a claim to another patient, the loader removes the former patient only if they have no other claims. If it fails, the database is unchanged. It never deletes a claim, so after `--rebuild` the database can still hold claims that are no longer in the file.

For a count without identifiers, run the following command. Add `--show-details` only when authorized to display patient details in a private terminal.

```
python -m db.query_patients
```
