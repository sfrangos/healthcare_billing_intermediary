ALTER TABLE payment_transactions
    ADD COLUMN transaction_date date,
    ADD COLUMN reference text CHECK (btrim(reference) <> '');
