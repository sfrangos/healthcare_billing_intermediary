-- Run once with psql in a new, dedicated database as its administrator.
\set ON_ERROR_STOP on
BEGIN;
CREATE ROLE billing_setup NOLOGIN;
CREATE ROLE billing_loader NOLOGIN;
CREATE ROLE billing_reader NOLOGIN;
CREATE SCHEMA billing AUTHORIZATION billing_setup;
REVOKE ALL ON SCHEMA billing FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
SET LOCAL ROLE billing_setup;
SET LOCAL search_path TO billing;
\ir schema.sql
REVOKE ALL ON TABLE patients, claims, payment_transactions FROM PUBLIC;
GRANT USAGE ON SCHEMA billing TO billing_loader, billing_reader;
GRANT SELECT ON patients, claims, payment_transactions TO billing_reader;
GRANT SELECT, INSERT, UPDATE, DELETE ON patients TO billing_loader;
GRANT SELECT, INSERT, UPDATE ON claims TO billing_loader;
GRANT INSERT, DELETE ON payment_transactions TO billing_loader;
GRANT SELECT (internal_billing_id) ON payment_transactions TO billing_loader;
COMMIT;
