BEGIN;

CREATE TABLE payment_transactions (
    transaction_id      text PRIMARY KEY,
    internal_billing_id text NOT NULL REFERENCES claims ON DELETE CASCADE,
    record_version      integer NOT NULL CHECK (record_version > 0),
    payer               text NOT NULL CHECK (payer IN ('Insurer', 'Patient')),
    kind                text NOT NULL CHECK (kind IN ('Payment', 'Refund')),
    amount              numeric(12, 2) NOT NULL CHECK (amount <> 0 AND amount <> 'NaN'),
    opening_balance     boolean NOT NULL,
    source_file         text NOT NULL,
    UNIQUE (internal_billing_id, record_version, payer, kind)
);

-- Use the same signed cents and opening flag as etl/payment_history.py.
INSERT INTO payment_transactions
    (transaction_id, internal_billing_id, record_version, payer, kind, amount, opening_balance, source_file)
SELECT 'txn_' || left(encode(sha256(convert_to(concat_ws('|',
           internal_billing_id, record_version, payer, kind, (amount * 100)::bigint, 1, source_file
       ), 'UTF8')), 'hex'), 24),
       internal_billing_id, record_version, payer, kind, amount, true, source_file
FROM claims
CROSS JOIN LATERAL (VALUES
    ('Insurer', 'Payment', insurance_paid),
    ('Patient', 'Payment', patient_paid),
    ('Insurer', 'Refund', -insurance_refund),
    ('Patient', 'Refund', -patient_refund)
) AS opening(payer, kind, amount)
WHERE amount <> 0;

COMMIT;
