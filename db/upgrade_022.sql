ALTER TABLE claims
    ADD COLUMN adjustment_amount numeric(12, 2) NOT NULL DEFAULT 0 CHECK (adjustment_amount <> 'NaN'),
    ADD COLUMN write_off_amount numeric(12, 2) NOT NULL DEFAULT 0 CHECK (write_off_amount >= 0 AND write_off_amount <> 'NaN');
