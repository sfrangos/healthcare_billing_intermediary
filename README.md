# Healthcare Billing Intermediary

A Python pipeline that reads medical billing files from different providers, rejects invalid records, keeps the latest version of each claim, and groups the claims by patient.

## What It Does

Each billing system sends JSON in its own schema. The pipeline converts them all to one set of fields and writes three files:

- `medical_billing_consolidated.json` has the latest valid version of every claim.
- `medical_billing_erroneous.json` has the rejected records and the reasons.
- `medical_billing_patient_view.json` has the consolidated claims grouped by patient.

Use it to combine claim files from several providers, find records to send back for correction, or look up one patient's claims.

**The sample data is made up. Do not put real patient data in this repo:** it is public, and Git tracks the input and output folders. See [story 014](.stories/014-protect-patient-data.md).

### Quick start

With Python 3.10 or newer, from the project folder:

```
python main.py
```

Then open the files in `billing_output_files/`. The pipeline needs no other packages. The full steps are below.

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

### 3. Run the pipeline

```
python main.py
```

This reads every `.json` file in `billing_input_files/` and replaces the three files in `billing_output_files/`. With the sample data in this repo, the log ends with 87 consolidated records, 15 erroneous records and 75 patients.

### 4. Run it again

The pipeline adds `.processed` to the name of each input file it reads. If a different file already has that name, it adds a number too, such as `claims.json.1.processed`. A second run with no new files stops with `No JSON input files found`. Add new `.json` files, or bring the sample files back:

```
git restore billing_input_files
```

Each run builds the output from the files it reads in that run. It does not add to the previous output, so remove the `.processed` suffix from any older file you still want included.

If an input file is malformed or has an unknown schema, the run stops and names the file. Nothing is changed, so fix or remove that file and run again.

### Use your own files

1. Put your `.json` files in `billing_input_files/`. Each must use one of the [supported schemas](#supported-input-schemas).
2. Move out any sample files you do not want in the results.
3. Name the files so that newer ones sort last, for example with a date like `claims_20260219.json`. Files load in name order, and the last version of a claim wins.
4. Run `python main.py`.
5. Check `medical_billing_erroneous.json` for rejected records.

### Run one step

Consolidate the billing data only:

```
python -m etl.etl_merge_medical_billing
```

Build the patient view from an existing consolidated file:

```
python -m etl.build_patient_claims_view
```

### Call it from Python

Run this from the project folder. It reads only the files you name, and writes the results to a folder of your choice:

```python
from pathlib import Path

from etl.build_patient_claims_view import build_patient_view
from etl.etl_merge_medical_billing import build_fresh_consolidated

reports = Path("reports")
consolidated = build_fresh_consolidated(
    input_files=["claims_20260219.json"],
    output_path=reports / "claims.json",
    error_output_path=reports / "rejected.json",
)
build_patient_view(consolidated, reports / "patients.json")
```

File names are relative to `billing_input_files/`. The files are still renamed to `.processed`.

### Run the tests

```
python -m pytest
```

### If something goes wrong

| Message | What to do |
|---|---|
| `No JSON input files found` | Every file is already processed. Add new files, or run `git restore billing_input_files` for the samples. |
| `Malformed JSON in input file ...` | The named file is not valid JSON or not UTF-8. Fix or remove it. |
| `Unsupported schema in input file ...` | The named file has neither `billing_entries` nor `claims_payload` at the top level. |
| `Unexpected structure in input file ...` | A section of the named file is empty or the wrong type, such as `"billing_entries": null`. |
| `PermissionError` | An input or output file is open in another program. Close it and run again. |
| `Python was not found` on Windows | Use `py` instead of `python`, or turn off the `python.exe` alias in Settings > Apps > Advanced app settings > App execution aliases. |

## What It Produces

Every run replaces three files in `billing_output_files/`.

### medical_billing_consolidated.json

The latest valid version of every claim. `etl_summary` has the counts for the run and for each input file. `consolidated_billing_entries` has the claims, with the [fields listed below](#canonical-record-fields). Shortened example:

```json
{
  "etl_summary": {
    "total_records_loaded": 87,
    "replacements_applied": 24,
    "erroneous_records_filtered": 15
  },
  "consolidated_billing_entries": [
    {
      "claim_lifecycle_id": "CLM-LIFE-NPI-1376592048-RMG-0001",
      "patient_name": "James Carter",
      "charge_amount": 165.0,
      "insurance_paid": 78.0,
      "patient_paid": 22.5,
      "remaining_balance": 64.5,
      "payment_status": "Pending"
    }
  ]
}
```

### medical_billing_erroneous.json

The rejected records. Each has its source file, its IDs, every reason it was rejected, and the full record. Shortened example:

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

One entry per patient, sorted by name, with that patient's claims sorted by service date. It does not include balances yet, see [story 011](.stories/011-show-balances-in-the-patient-view.md). Shortened example:

```json
{
  "total_patients": 75,
  "total_claims": 87,
  "patients": [
    {
      "patient_id": "PT-1020",
      "patient_name": "Abigail Perez",
      "total_claims": 1,
      "claims": [
        {
          "claim_id": "RMG-0020",
          "service_date": "2026-01-12",
          "service_description": "Psychotherapy 45 minutes",
          "claim_status": "Pending",
          "charge_amount": 220.0
        }
      ]
    }
  ]
}
```

## Known Gaps

These matter most before you rely on the results:

- Totals are not checked against each other, so a claim can be accepted with amounts that do not add up ([007](.stories/007-catch-amounts-that-do-not-add-up.md)).
- Each run starts over instead of adding to earlier results ([008](.stories/008-carry-claims-over-between-runs.md)).
- `internal_billing_id` can change when a provider sends an update, so do not use it to follow a claim over time ([009](.stories/009-track-claim-versions.md)).
- `main.py` has no options. Even `--help` runs the pipeline ([013](.stories/013-run-with-command-line-options.md)).

The [stories list](.stories/README.md) has the rest, with priorities.

## Project Structure

```
healthcare_billing_intermediary/
├── main.py                              Pipeline orchestrator (entry point)
├── requirements.txt                     Python dependencies
├── README.md                            Project documentation
├── etl/                                 Core ETL package
│   ├── __init__.py
│   ├── etl_merge_medical_billing.py     Read, normalize, validate, dedupe, write
│   ├── billing_normalizers.py           Schema-specific normalizers (RMG, SVP)
│   ├── billing_validators.py            Record-level validation rules
│   ├── paths.py                         Input and output file locations
│   └── build_patient_claims_view.py     Patient-centric view builder
├── db/                                  Database utilities
│   ├── __init__.py
│   ├── postgres_connection.py           PostgreSQL connection utility
│   └── query_patients.py                Standalone DB query script
├── tests/                               Unit tests
│   ├── __init__.py
│   └── test_billing_etl.py              Validation and ETL tests
├── .stories/                            User stories and acceptance criteria
├── billing_input_files/                 Drop JSON input files here
└── billing_output_files/                Pipeline writes output files here
```

## Supported Input Schemas

The pipeline picks the schema from the file's top-level keys.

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
| Insurer owes | `insurance_due` | `insurer_due_amt` |
| Patient owes | `patient_responsibility` | `member_due_amt` |
| Insurer paid | `insurance_paid` | `insurer_paid_amt` |
| Patient paid | `patient_paid` | `member_paid_amt` |
| Balance left | `remaining_balance` | `open_balance_amt` |
| Status | `payment_status` | `claim_state` |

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
      "charge_amount": 165.0,
      "insurance_due": 120.0,
      "patient_responsibility": 45.0,
      "insurance_paid": 0.0,
      "patient_paid": 0.0,
      "remaining_balance": 165.0,
      "payment_status": "Pending"
    }
  ]
}
```

Fields left out of a claim are written as `null`. The [validation rules](#validation-rules) say which ones are required.

## Canonical Record Fields

After normalization every record has these fields:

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
| `charge_amount` | Total billed amount |
| `insurance_due` | Amount the insurer owes |
| `patient_responsibility` | Amount the patient owes |
| `insurance_paid` | Amount the insurer has paid |
| `patient_paid` | Amount the patient has paid |
| `remaining_balance` | Outstanding balance |
| `payment_status` | Claim status (e.g. Pending, Complete) |
| `internal_billing_id` | SHA-256-based ID generated by the pipeline |
| `source_native_id_field` | Name of the ID field in the source schema |
| `source_native_id` | Value of the native ID |
| `record_version` | Always 1 for now, see [story 009](.stories/009-track-claim-versions.md) |

## Validation Rules

Every normalized record is checked against these rules before it enters the consolidated output. Records that fail any check are routed to the erroneous output file.

- `patient_id` is required.
- `claim_lifecycle_id` is required for RMG records; `claim_tracking_id` is required for SVP records.
- IDs and `patient_name` must be text or a number, not a list or object.
- `date_of_birth` and `service_date` must be valid dates in YYYY-MM-DD format.
- All financial fields (`charge_amount`, `insurance_due`, `patient_responsibility`, `insurance_paid`, `patient_paid`, `remaining_balance`) must be numeric and finite.
- `charge_amount`, `insurance_due`, and `patient_responsibility` must not be negative.
- `insurance_paid` must not exceed `insurance_due`.
- If `payment_status` is "Complete", `remaining_balance` must not be positive.

## Deduplication

When the same claim appears in multiple input files, the pipeline keeps the version from the latest file (by load order). Duplicates are identified by `claim_lifecycle_id` (RMG) or `claim_tracking_id` (SVP). If neither is present, a fallback key of `(source_schema, provider_id, record_id)` is used.

## Adding a New Schema

1. Create a new class in `billing_normalizers.py` that extends `BaseClaimNormalizer`.
2. Set `source_schema` to a unique name (e.g. `"schema_xyz"`).
3. Implement `can_handle()` to detect the schema by a top-level key.
4. Implement `normalize_rows()` to map source fields to the canonical fields listed above.
5. Add an instance to the `DEFAULT_NORMALIZER_REGISTRY` list.
6. If the new schema has a unique tracking ID field, update the validator in `billing_validators.py`, and update `_source_id_field_name`, `_lifecycle_dedupe_key` and `_compute_internal_billing_id` in `etl_merge_medical_billing.py`.

## PostgreSQL Utility

`postgres_connection.py` opens PostgreSQL connections using these environment variables:

| Variable | Default |
|---|---|
| `PGHOST` | `localhost` |
| `PGPORT` | `5432` |
| `PGDATABASE` | `postgres` |
| `PGUSER` | `postgres` |
| `PGPASSWORD` | *(empty)* |
| `PGSSLMODE` | *(not set)* |

It uses `psycopg` (v3) if installed, otherwise `psycopg2`.

Check the connection:

```
python -m db.postgres_connection
```

Print every row of the `patients` table:

```
python -m db.query_patients
```

The pipeline does not use the database, and nothing in this repo creates the `patients` table. It must already exist.
