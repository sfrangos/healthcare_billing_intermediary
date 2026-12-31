ALTER TABLE payment_transactions
    ADD COLUMN payment_method text CHECK (payment_method IN (
        'Cash', 'Check', 'Credit Card', 'Debit Card', 'ACH', 'EFT', 'Wire Transfer', 'Digital Wallet', 'Other'
    ));
