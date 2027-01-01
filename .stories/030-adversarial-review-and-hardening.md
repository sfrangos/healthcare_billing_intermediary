# 030 Adversarial review and hardening

**Status** — Done

As a billing operations owner, I want bugs, validation gaps, security edge cases, and documentation drift identified by adversarial review fixed and covered by regression tests.

## Acceptance criteria

- Reject invalid JSON numeric tokens (`NaN`, `Infinity`, `1e999`) and NUL bytes in text fields, identifiers, dates, codes, statuses, and payment methods using exact `str` checks. Validate provider metadata text fields (`provider_type`, `provider_address`, `provider_phone`) and canonicalize `-0.0` to `0.0` during JSON parsing.
- Collect and report all invalid or unmatched payment detail errors across all supplied payment and refund detail blocks in a single rejected record without echoing submitted values.
- Coerce all validator-accepted numeric text fields (`provider_id`, `provider_name`, `insurance_provider`, `department`, `service_description`) to text before loading into PostgreSQL.
- Check Windows reparse points in recovery inspection and retention counts (with hard-link checks), compare ledger entries strictly with `_same_json`, and use case-insensitive constant-time SHA-256 comparison in backup restore.
- Harden Windows workstation checks and packaging: allow generic read/execute bits in `InheritOnly` ACEs while rejecting generic write/all bits, reject UAC split-token administrator accounts during standard operator checks, validate the release directory before reading `site.json`, report port conflicts and `KeyboardInterrupt` cleanly in `workstation.py`, validate zip archive entries and constant-time digests in `ops/install.py`, and use `argparse` in `ops/package.py`.
- Harden the local UI server and browser client: enforce single ASCII `Content-Length` with no `Transfer-Encoding`, check regular files and reject future-dated reopen markers, create POSIX reopen markers with `0o600` permissions, parse JSON errors safely in `app.js`, prevent `visibilitychange`/`checkSession` races, clear stale tables when results become empty, set `type="button"` on pagination controls, and format unchanged counts consistently.
- Update `README.md` project structure with `workstation.py`, `etl/audit.py`, `etl/backup.py`, `db/provision.sql`, and `ops/`.

## Checks

- `tests/test_validators.py`, `tests/test_payment_details.py`, `tests/test_consolidation.py`, `tests/test_database.py`
- `tests/test_backup.py`, `tests/test_recovery.py`, `tests/test_data_protection.py`
- `tests/test_workstation.py`, `tests/check_workstation.ps1`, `tests/test_ui.py`
