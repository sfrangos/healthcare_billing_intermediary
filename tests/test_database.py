"""These tests need PostgreSQL. Set BILLING_TEST_DB=1 and the PG* variables to run them.

They work in a temporary schema and remove it afterwards.
"""

import json
import os
import re
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from etl.json_files import read_consolidated
from etl.paths import CONSOLIDATED_NAME
from etl.pipeline import run_pipeline
from tests.helpers import read, sample_row, write_rmg_file

if os.getenv("BILLING_TEST_DB") != "1":
    pytest.skip("BILLING_TEST_DB is not set", allow_module_level=True)

from db.load_claims import load_claims, main  # noqa: E402
from db.postgres_connection import postgres_connection, psycopg  # noqa: E402
from db.query_patients import main as query_main, print_all_patients  # noqa: E402
from db.setup_database import create_tables  # noqa: E402
from etl.claim_ledger import internal_billing_id  # noqa: E402


def query(sql: str) -> list[tuple]:
    with postgres_connection() as conn, conn.cursor() as cur:
        cur.execute(sql)
        return cur.fetchall()


def execute(sql: str) -> None:
    with postgres_connection() as conn, conn.cursor() as cur:
        cur.execute(sql)
        conn.commit()


@pytest.fixture(autouse=True)
def temporary_schema(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    schema = f"billing_test_{uuid.uuid4().hex[:12]}"
    execute(f"CREATE SCHEMA {schema}")
    monkeypatch.setenv("PGOPTIONS", f"-c search_path={schema}")
    yield
    execute(f"DROP SCHEMA {schema} CASCADE")


def claims_file(folder: Path, *changes: dict) -> Path:
    rows = []
    for change in changes:
        row = {**sample_row(), "source_file": "a.json", "record_version": 1, "has_rejected_update": False, **change}
        rows.append({**row, "internal_billing_id": internal_billing_id(row)})
    path = folder / "consolidated.json"
    path.write_text(json.dumps({"consolidated_billing_entries": rows}), encoding="utf-8")
    return path


SECOND = {"claim_lifecycle_id": "CLM-2", "patient_id": 7, "patient_name": None, "record_id": 12}


def test_every_claim_is_loaded_once(tmp_path: Path) -> None:
    create_tables()
    path = claims_file(tmp_path, {}, {"claim_lifecycle_id": "CLM-3"}, SECOND)
    assert load_claims(path) == 3
    assert load_claims(path) == 3
    assert query("SELECT count(*) FROM claims") == [(3,)]
    assert query("SELECT count(*) FROM patients") == [(2,)]


def test_update_replaces_the_claim(tmp_path: Path) -> None:
    create_tables()
    load_claims(claims_file(tmp_path, {}))
    change = {"insurance_paid": 129.45, "remaining_balance": 45.55, "record_version": 2, "patient_name": "J. Carter"}
    load_claims(claims_file(tmp_path, change))
    rows = query(
        "SELECT remaining_balance::text, record_version, patient_name FROM claims JOIN patients USING (patient_key)"
    )
    assert rows == [("45.55", 2, "J. Carter")]
    assert query("SELECT count(*) FROM patients") == [(1,)]


def test_failed_load_changes_nothing(tmp_path: Path) -> None:
    create_tables()
    load_claims(claims_file(tmp_path, {}))
    with pytest.raises(Exception, match="(?i)date"):
        change = {"insurance_paid": 130, "patient_paid": 44, "remaining_balance": 1.0}
        load_claims(claims_file(tmp_path, change, {**SECOND, "service_date": "not-a-date"}))
    assert query("SELECT remaining_balance::text FROM claims") == [("175.00",)]
    assert query("SELECT count(*) FROM patients") == [(1,)]


def test_load_error_does_not_show_patient_details(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    create_tables()
    path = claims_file(tmp_path, {"remaining_balance": None})
    assert main([str(path)]) == 1
    err = capsys.readouterr().err
    assert "nothing was loaded" in err and "remaining_balance" in err
    assert "I10" not in err and "PT-" not in err and "James Carter" not in err


def test_load_reports_a_missing_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(tmp_path / "missing.json")]) == 1
    err = capsys.readouterr().err
    assert "file not found" in err and "missing.json" not in err


def test_setup_refuses_to_touch_existing_tables() -> None:
    execute("CREATE TABLE claims (note text)")
    with pytest.raises(Exception, match="already exists"):
        create_tables()
    assert query("SELECT to_regclass('patients') IS NULL") == [(True,)]


def test_patients_are_printed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    create_tables()
    print_all_patients()
    assert "No records found" in capsys.readouterr().out
    load_claims(claims_file(tmp_path, {}))
    print_all_patients()
    out = capsys.readouterr().out
    assert "Total records: 1" in out and "James Carter" in out


def test_load_preserves_unrelated_patients(tmp_path: Path) -> None:
    create_tables()
    execute("INSERT INTO patients VALUES ('unrelated', 'other', NULL, '1980-01-01')")
    load_claims(claims_file(tmp_path, {}))
    load_claims(claims_file(tmp_path, {"patient_name": "Changed"}))
    assert query("SELECT count(*) FROM patients") == [(2,)]
    assert query("SELECT patient_id FROM patients WHERE patient_key = 'unrelated'") == [("other",)]


def test_invalid_date_is_not_echoed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    create_tables()
    path = claims_file(tmp_path, {"date_of_birth": "private-patient-value"})
    assert main([str(path)]) == 1
    assert "private-patient-value" not in capsys.readouterr().err


def test_query_requires_explicit_details(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    create_tables()
    load_claims(claims_file(tmp_path, {}))
    assert query_main([]) == 0
    assert capsys.readouterr().out.strip() == "Total records: 1"
    assert query_main(["--show-details"]) == 0
    assert "James Carter" in capsys.readouterr().out


def test_upgrade_preserves_legacy_claims_and_upserts_adjustments(tmp_path: Path) -> None:
    create_tables()
    load_claims(claims_file(tmp_path, {}))
    execute("ALTER TABLE claims DROP COLUMN write_off_amount, DROP COLUMN adjustment_amount")
    upgrade = Path(__file__).resolve().parents[1] / "db" / "upgrade_022.sql"
    execute(upgrade.read_text(encoding="utf-8"))
    sql = "SELECT adjustment_amount::text, write_off_amount::text, remaining_balance::text FROM claims"
    assert query(sql) == [("0.00", "0.00", "175.00")]
    adjusted = {"adjustment_amount": -5.25, "write_off_amount": 10.50,
                "insurance_due": 114.25, "remaining_balance": 159.25}
    for _ in range(2):
        load_claims(claims_file(tmp_path, adjusted))
    assert query(sql) == [("-5.25", "10.50", "159.25")]
    load_claims(claims_file(tmp_path, {}))
    assert query(sql) == [("0.00", "0.00", "175.00")]


@pytest.mark.parametrize("change", [
    {"adjustment_amount": 0.001}, {"write_off_amount": None}, {"write_off_amount": -1},
    {"adjustment_amount": 5}, {"insurance_paid": "3"}, {"charge_amount": None},
    {"adjustment_amount": 1, "insurance_due": 131, "remaining_balance": 176, "payment_status": "Complete"},
])
def test_invalid_adjustment_prevents_partial_load(tmp_path: Path, change: dict) -> None:
    create_tables()
    with pytest.raises(ValueError):
        load_claims(claims_file(tmp_path, {}, {**SECOND, **change}))
    assert query("SELECT count(*) FROM claims") == [(0,)]
    assert query("SELECT count(*) FROM patients") == [(0,)]


def test_payment_status_is_normalized_and_invalid_batch_preserves_claims(tmp_path: Path) -> None:
    create_tables()
    partial = {"payment_status": "partially PAID", "insurance_paid": 100, "remaining_balance": 75}
    assert load_claims(claims_file(tmp_path, partial)) == 1
    paid = {"payment_status": "paid", "insurance_paid": 130, "patient_paid": 45, "remaining_balance": 0}
    with pytest.raises(ValueError, match="payment_status"):
        load_claims(claims_file(tmp_path, paid, {**SECOND, "payment_status": "Paid"}))
    sql = "SELECT payment_status, remaining_balance FROM claims"
    assert query(sql) == [("Partially Paid", 75)]
    assert load_claims(claims_file(tmp_path, paid)) == 1
    assert query(sql) == [("Paid", 0)]


def test_upgrade_preserves_claims_and_loads_refunds_once(tmp_path: Path) -> None:
    create_tables()
    load_claims(claims_file(tmp_path, {}))
    execute("ALTER TABLE claims DROP COLUMN insurance_refund, DROP COLUMN patient_refund")
    upgrade = Path(__file__).resolve().parents[1] / "db" / "upgrade_024.sql"
    execute(upgrade.read_text(encoding="utf-8"))
    sql = "SELECT insurance_refund::text, patient_refund::text, remaining_balance::text FROM claims"
    assert query(sql) == [("0.00", "0.00", "175.00")]
    refund = {"insurance_paid": 140, "patient_paid": 50, "insurance_refund": 10,
              "patient_refund": 4.99, "remaining_balance": -0.01, "payment_status": "Overpaid"}
    for _ in range(2):
        assert load_claims(claims_file(tmp_path, refund)) == 1
    assert query(sql) == [("10.00", "4.99", "-0.01")]
    invalid = {**SECOND, **refund, "insurance_refund": 11, "patient_refund": 3.99}
    with pytest.raises(ValueError, match="refunds"):
        load_claims(claims_file(tmp_path, {}, invalid))
    assert query(sql) == [("10.00", "4.99", "-0.01")]
    assert load_claims(claims_file(tmp_path, {})) == 1
    assert query(sql) == [("0.00", "0.00", "175.00")]


def test_upgrade_backfills_same_openings_as_legacy_import(tmp_path: Path) -> None:
    create_tables()
    paid = {"insurance_paid": 140, "patient_paid": 50, "insurance_refund": 10, "patient_refund": 4.99,
            "remaining_balance": -0.01, "record_version": 3, "source_file": "crédit|a.json"}
    path = claims_file(tmp_path, paid, SECOND)
    data = read(path)
    data["consolidated_billing_entries"][0]["internal_billing_id"] = "mbid_legacy"
    path.write_text(json.dumps(data), encoding="utf-8")
    load_claims(path)
    execute("DROP TABLE payment_transactions")
    upgrade = Path(__file__).resolve().parents[1] / "db" / "upgrade_025.sql"
    execute(upgrade.read_text(encoding="utf-8"))
    execute(upgrade.with_name("upgrade_026.sql").read_text(encoding="utf-8"))
    execute(upgrade.with_name("upgrade_027.sql").read_text(encoding="utf-8"))
    missing = """SELECT count(*) FROM payment_transactions
                 WHERE transaction_date IS NULL AND reference IS NULL AND payment_method IS NULL"""
    assert query(missing) == [(4,)]
    rows = read_consolidated(path)["consolidated_billing_entries"]
    expected = sorted((e["transaction_id"], e["payer"], e["kind"], float(e["amount"]), 3, True, "crédit|a.json")
                      for e in rows[0]["payment_history"])
    sql = """SELECT transaction_id, payer, kind, amount::float8, record_version, opening_balance, source_file
             FROM payment_transactions ORDER BY transaction_id"""
    assert len(expected) == 4 and query(sql) == expected
    assert load_claims(path) == 2
    assert query(sql) == expected


def test_transaction_load_and_rollback_preserve_other_histories(tmp_path: Path) -> None:
    create_tables()
    paid = {"patient_paid": 10, "remaining_balance": 165}
    load_claims(claims_file(tmp_path, {**SECOND, **paid}))
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()
    write_rmg_file(inputs / "a.json", paid, {"patient_paid": 9, "remaining_balance": 166})
    run_pipeline(inputs, outputs)
    path = outputs / CONSOLIDATED_NAME
    for _ in range(2):
        assert load_claims(path) == 1
    sql = "SELECT source_file, record_version, amount FROM payment_transactions ORDER BY record_version"
    assert query(sql) == [("a.json", 1, 10), ("a.json", 1, 10), ("a.json", 2, -1)]
    execute("ALTER TABLE payment_transactions ADD CHECK (record_version < 3)")
    write_rmg_file(inputs / "b.json", {})
    run_pipeline(inputs, outputs)
    with pytest.raises(psycopg.errors.CheckViolation):
        load_claims(path)
    assert query(sql) == [("a.json", 1, 10), ("a.json", 1, 10), ("a.json", 2, -1)]
    assert query("SELECT patient_paid FROM claims ORDER BY patient_paid") == [(9,), (10,)]
    data = read(path)
    data["consolidated_billing_entries"][0]["payment_history"][0]["amount"] = 11
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="history"):
        load_claims(path)
    assert query("SELECT count(*) FROM payment_transactions") == [(3,)]


def test_transaction_details_update_in_place_and_invalid_batch_rolls_back(tmp_path: Path) -> None:
    create_tables()
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()
    path = outputs / CONSOLIDATED_NAME
    paid = {"patient_paid": 10, "remaining_balance": 165, "patient_payment_reference": "00017"}
    write_rmg_file(inputs / "first.json", paid)
    run_pipeline(inputs, outputs)
    load_claims(path)
    sql = """SELECT transaction_id, record_version, source_file, transaction_date::text, reference
             FROM payment_transactions"""
    original, = query(sql)
    assert original[1:] == (1, "first.json", None, "00017")
    correction = {**paid, "patient_payment_date": "2026-01-05", "patient_payment_reference": "A'B-002"}
    write_rmg_file(inputs / "second.json", correction)
    run_pipeline(inputs, outputs)
    for _ in range(2):
        load_claims(path)
    expected = [(*original[:3], "2026-01-05", "A'B-002")]
    assert query(sql) == expected
    data = read(path)
    data["consolidated_billing_entries"][0]["payment_history"][0]["reference"] = "invalid\x00"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="reference"):
        load_claims(path)
    assert query(sql) == expected


def test_method_upgrade_preserves_details_and_reload_keeps_ids(tmp_path: Path) -> None:
    create_tables()
    inputs, outputs = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()
    path = outputs / CONSOLIDATED_NAME
    paid = {"insurance_paid": 130, "patient_paid": 45, "remaining_balance": 0,
            "patient_payment_reference": "0017", "patient_payment_date": "2026-01-08"}
    write_rmg_file(inputs / "a.json", paid)
    run_pipeline(inputs, outputs)
    load_claims(path)
    sql = """SELECT transaction_id, transaction_date::text, reference, payment_method
             FROM payment_transactions ORDER BY payer"""
    originals = query(sql)
    execute("ALTER TABLE payment_transactions DROP COLUMN payment_method")
    upgrade = Path(__file__).resolve().parents[1] / "db" / "upgrade_027.sql"
    execute(upgrade.read_text(encoding="utf-8"))
    assert query(sql) == originals
    assert [row[-1] for row in originals] == [None, None]
    correction = {**paid, "insurance_payment_method": "eft", "patient_payment_method": "Credit Card"}
    write_rmg_file(inputs / "b.json", correction)
    run_pipeline(inputs, outputs)
    for _ in range(2):
        load_claims(path)
    expected = [(*originals[0][:3], "EFT"), (*originals[1][:3], "Credit Card")]
    assert query(sql) == expected
    with pytest.raises(psycopg.errors.CheckViolation):
        execute("UPDATE payment_transactions SET payment_method = 'unsupported'")
    data = read(path)
    data["consolidated_billing_entries"][0]["payment_history"][0]["payment_method"] = "unsupported"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="method"):
        load_claims(path)
    assert query(sql) == expected


def test_workstation_provisioning_permissions() -> None:
    if not query("SELECT rolsuper FROM pg_roles WHERE rolname=current_user")[0][0]:
        pytest.skip("Temporary role creation requires an isolated administrator test cluster")
    folder = Path(__file__).resolve().parents[1] / "db"
    sql = (folder / "provision.sql").read_text(encoding="utf-8")
    sql = sql.split("BEGIN;")[1].split("COMMIT;")[0]
    # Keep cluster-wide roles inside a rolled-back transaction and avoid touching the shared public schema.
    prefix = "temp_" + uuid.uuid4().hex[:10]
    sql = re.sub(r"\bbilling(?=\b|_)", prefix, sql)
    sql = sql.replace("REVOKE CREATE ON SCHEMA public FROM PUBLIC;", "")
    sql = sql.replace(r"\ir schema.sql", (folder / "schema.sql").read_text(encoding="utf-8"))
    with postgres_connection() as conn, conn.cursor() as cur:
        cur.execute(sql)
        cur.execute("RESET ROLE")
        cur.execute(f"SET LOCAL ROLE {prefix}_loader")
        cur.execute("SELECT has_table_privilege('patients','DELETE'), has_table_privilege('claims','UPDATE'), "
                    "has_table_privilege('claims','DELETE'), has_table_privilege('payment_transactions','INSERT')")
        assert cur.fetchone() == (True, True, False, True)
        cur.execute("DELETE FROM payment_transactions WHERE internal_billing_id='example'")
        cur.execute("RESET ROLE")
        cur.execute(f"SET LOCAL ROLE {prefix}_reader")
        cur.execute("SELECT has_table_privilege('claims','SELECT'), has_table_privilege('patients','UPDATE'), "
                    "has_table_privilege('payment_transactions','DELETE'), has_schema_privilege(current_schema,'CREATE')")
        assert cur.fetchone() == (True, False, False, False)
        conn.rollback()


def test_numeric_provider_and_department_load_as_text(tmp_path: Path) -> None:
    create_tables()
    path = claims_file(tmp_path, {"provider_id": 123456, "department": 42})
    assert load_claims(path) == 1
    assert query("SELECT provider_id, department FROM claims") == [("123456", "42")]
