ALTER TABLE claims
    ADD COLUMN insurance_refund numeric(12, 2) NOT NULL DEFAULT 0 CHECK (insurance_refund >= 0 AND insurance_refund <> 'NaN'),
    ADD COLUMN patient_refund numeric(12, 2) NOT NULL DEFAULT 0 CHECK (patient_refund >= 0 AND patient_refund <> 'NaN');
