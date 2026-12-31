# Healthcare Billing Intermediary

A Python ETL pipeline that consolidates medical billing data from multiple providers and schemas into a unified format, validates records for data quality, deduplicates claims, and produces patient-centric views.

## What It Does

The pipeline accepts JSON files from different billing systems, each with its own schema. It normalizes everything into a single canonical format, runs validation checks, removes duplicates, and writes three output files:

- **Consolidated billing** -- all valid, deduplicated records in a unified schema.
- **Erroneous records** -- records that failed validation, with detailed error reasons.
- **Patient view** -- the same consolidated data reorganized by patient, with claims nested under each person.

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

The pipeline adds `.processed` to the name of each input file it reads. A second run with no new files stops with `No JSON input files found`. Add new `.json` files, or bring the sample files back:

```
git restore billing_input_files
```

Each run builds the output from the files it reads in that run. It does not add to the previous output, so remove the `.processed` suffix from any older file you still want included.

If an input file is malformed or has an unknown schema, the run stops and names the file. Nothing is changed, so fix or remove that file and run again.

### Run one step

Consolidate the billing data only:

```
python -m etl.etl_merge_medical_billing
```

Build the patient view from an existing consolidated file:

```
python -m etl.build_patient_claims_view
```

### Run the tests

```
python -m pytest
```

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

The pipeline auto-detects which schema a file uses and normalizes it accordingly.

### schema_rmg

Files contain a top-level `"billing_entries"` array and a `"provider"` object. Each entry uses field names like `entry_id`, `patient_id`, `patient_name`, `claim_lifecycle_id`, `charge_amount`, and `payment_status`.

### schema_svp

Files contain a top-level `"claims_payload"` array and a `"provider_profile"` object. Field names differ from RMG -- for example `member_id` instead of `patient_id`, `billed_amt` instead of `charge_amount`, `claim_tracking_id` instead of `claim_lifecycle_id`, and so on.

Both schemas are mapped to the same canonical set of fields during normalization.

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
| `record_version` | Version counter (starts at 1) |

## Validation Rules

Every normalized record is checked against these rules before it enters the consolidated output. Records that fail any check are routed to the erroneous output file.

- `patient_id` is required.
- `claim_lifecycle_id` is required for RMG records; `claim_tracking_id` is required for SVP records.
- `date_of_birth` and `service_date` must be valid dates in YYYY-MM-DD format.
- All financial fields (`charge_amount`, `insurance_due`, `patient_responsibility`, `insurance_paid`, `patient_paid`, `remaining_balance`) must be numeric and finite.
- `charge_amount`, `insurance_due`, and `patient_responsibility` must not be negative.
- `insurance_paid` must not exceed `insurance_due`.
- If `payment_status` is "Complete", `remaining_balance` must not be positive.

## Deduplication

When the same claim appears in multiple input files, the pipeline keeps the version from the latest file (by load order). Duplicates are identified by `claim_lifecycle_id` (RMG) or `claim_tracking_id` (SVP). If neither is present, a fallback key of `(source_schema, provider_id, record_id)` is used.

## Output Files

### medical_billing_consolidated.json

Contains an `etl_summary` object (input file sequence, per-file stats, dedup info, record counts) and a `consolidated_billing_entries` array with all valid deduplicated records.

### medical_billing_erroneous.json

Contains a `total_erroneous_records` count and an `erroneous_records` array. Each entry includes the source file, record identifiers, a list of validation errors, and the full record that failed.

### medical_billing_patient_view.json

Contains a `patients` array. Each patient object has `patient_id`, `patient_name`, `date_of_birth`, `total_claims`, and a `claims` array sorted by service date.

## Adding a New Schema

1. Create a new class in `billing_normalizers.py` that extends `BaseClaimNormalizer`.
2. Set `source_schema` to a unique name (e.g. `"schema_xyz"`).
3. Implement `can_handle()` to detect the schema by a top-level key.
4. Implement `normalize_rows()` to map source fields to the canonical fields listed above.
5. Add an instance to the `DEFAULT_NORMALIZER_REGISTRY` list.
6. If the new schema has a unique tracking ID field, update the validator in `billing_validators.py` and the `_source_id_field_name` function in `etl_merge_medical_billing.py`.

## PostgreSQL Utility

`postgres_connection.py` provides a reusable context manager for PostgreSQL connections. It reads credentials from environment variables:

| Variable | Default |
|---|---|
| `PGHOST` | `localhost` |
| `PGPORT` | `5432` |
| `PGDATABASE` | `postgres` |
| `PGUSER` | `postgres` |
| `PGPASSWORD` | *(empty)* |
| `PGSSLMODE` | *(not set)* |

Supports both `psycopg` (v3) and `psycopg2` as drivers, with automatic fallback.

Check the connection:

```
python -m db.postgres_connection
```

Print every row of the `patients` table:

```
python -m db.query_patients
```

The pipeline does not use the database, and nothing in this repo creates the `patients` table. It must already exist.
