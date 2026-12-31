CREATE TABLE patients (
    patient_key   text PRIMARY KEY,
    patient_id    text NOT NULL,
    patient_name  text,
    date_of_birth date NOT NULL
);

CREATE TABLE claims (
    internal_billing_id    text PRIMARY KEY,
    patient_key            text NOT NULL REFERENCES patients,
    claim_lifecycle_id     text,
    claim_tracking_id      text,
    record_id              text,
    record_version         integer NOT NULL,
    has_rejected_update    boolean NOT NULL,
    provider_id            text,
    provider_name          text,
    insurance_provider     text,
    service_date           date NOT NULL,
    department             text,
    service_description    text,
    cpt_code               text NOT NULL,
    icd10_code             text NOT NULL,
    payment_status         text NOT NULL,
    charge_amount          numeric(12, 2) NOT NULL,
    adjustment_amount      numeric(12, 2) NOT NULL DEFAULT 0 CHECK (adjustment_amount <> 'NaN'),
    write_off_amount       numeric(12, 2) NOT NULL DEFAULT 0 CHECK (write_off_amount >= 0 AND write_off_amount <> 'NaN'),
    insurance_due          numeric(12, 2) NOT NULL,
    patient_responsibility numeric(12, 2) NOT NULL,
    insurance_paid         numeric(12, 2) NOT NULL,
    patient_paid           numeric(12, 2) NOT NULL,
    insurance_refund       numeric(12, 2) NOT NULL DEFAULT 0 CHECK (insurance_refund >= 0 AND insurance_refund <> 'NaN'),
    patient_refund         numeric(12, 2) NOT NULL DEFAULT 0 CHECK (patient_refund >= 0 AND patient_refund <> 'NaN'),
    remaining_balance      numeric(12, 2) NOT NULL,
    source_file            text NOT NULL
);

CREATE INDEX claims_patient_key_idx ON claims (patient_key);

CREATE TABLE payment_transactions (
    transaction_id      text PRIMARY KEY,
    internal_billing_id text NOT NULL REFERENCES claims ON DELETE CASCADE,
    record_version      integer NOT NULL CHECK (record_version > 0),
    payer               text NOT NULL CHECK (payer IN ('Insurer', 'Patient')),
    kind                text NOT NULL CHECK (kind IN ('Payment', 'Refund')),
    amount              numeric(12, 2) NOT NULL CHECK (amount <> 0 AND amount <> 'NaN'),
    opening_balance     boolean NOT NULL,
    payment_method      text CHECK (payment_method IN (
        'Cash', 'Check', 'Credit Card', 'Debit Card', 'ACH', 'EFT', 'Wire Transfer', 'Digital Wallet', 'Other'
    )),
    transaction_date    date,
    reference           text CHECK (btrim(reference) <> ''),
    source_file         text NOT NULL,
    UNIQUE (internal_billing_id, record_version, payer, kind)
);
