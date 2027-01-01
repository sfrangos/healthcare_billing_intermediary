"""Package only the reviewed runtime files from the tested commit."""

import argparse
import hashlib
import os
import subprocess
from pathlib import Path
from zipfile import ZipFile

FILES = """
workstation.py PRIVACY.md requirements.txt
ops/Check.ps1 ops/Policy.ps1 ops/RUNBOOK.md
db/__init__.py db/load_claims.py db/postgres_connection.py db/query_patients.py
db/schema.sql db/provision.sql db/upgrade_022.sql db/upgrade_024.sql db/upgrade_025.sql db/upgrade_026.sql db/upgrade_027.sql
etl/__init__.py etl/audit.py etl/backup.py etl/billing_normalizers.py etl/billing_validators.py
etl/build_billing_summary.py etl/build_patient_claims_view.py etl/claim_ledger.py etl/diagnostics.py
etl/etl_merge_medical_billing.py etl/json_files.py etl/money.py etl/paths.py etl/payment_history.py
etl/pipeline.py etl/recovery.py etl/retention.py etl/run_files.py etl/samples.py
ui/__init__.py ui/app.js ui/index.html ui/server.py ui/style.css
sample_data/sample_billing_file.json
""".split()


def package(output: Path) -> Path:
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    output.mkdir()
    archive = output / f"billing-{commit}.zip"
    subprocess.run(
        ["git", "-c", "core.autocrlf=false", "archive", "--format=zip", "-o", archive, commit, "--", *FILES],
        env=dict(os.environ, TZ="UTC"), check=True,
    )
    with ZipFile(archive) as bundle:
        if bundle.comment.decode() != commit or {i.filename for i in bundle.infolist() if not i.is_dir()} != set(FILES):
            raise ValueError("Unexpected package contents")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".sha256").write_text(digest + "\n", encoding="ascii")
    installer = subprocess.check_output(["git", "show", f"{commit}:ops/install.py"])
    (output / "install.py").write_bytes(installer)
    print(f"Installer SHA256 {hashlib.sha256(installer).hexdigest()}")
    print(f"Commit {commit} package SHA256 {digest}")
    return archive


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    package(parser.parse_args().output)
