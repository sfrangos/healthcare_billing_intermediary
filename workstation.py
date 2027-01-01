"""Entry point for the installed, single-operator Windows release."""

import json
import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from etl.audit import audited, event_log, powershell
from etl.backup import backup, check_directory, restore
from etl.diagnostics import BillingError, BillingParser, report_error
from etl.etl_merge_medical_billing import read_ledger_pair
from etl.json_files import unique_fields
from etl.paths import BASE_DIR, CONSOLIDATED_NAME, SAMPLE_BILLING_FILE, check_live_folders, require_regular_file
from etl.pipeline import run_pipeline
from etl.recovery import check_recovery
from etl.run_files import lock_folder
from etl.samples import read_sample
from ui import server


def self_test() -> None:
    with TemporaryDirectory() as work:
        folder = Path(work)
        data = folder / "data"
        (data / "input").mkdir(parents=True)
        (data / "input/sample.json").write_bytes(read_sample(SAMPLE_BILLING_FILE))
        run_pipeline(data / "input", data / "output")
        digest = backup(data, folder / "copy", "synthetic")
        restore(folder / "copy", folder / "restored", "synthetic", digest)
        if not server.read_results(folder / "restored/output"):
            raise BillingError("Sample restore failed.")
    print("Synthetic import, backup and restore passed.")


def read_site(releases: Path) -> tuple[Path, Path, UUID, str]:
    config = releases / "site.json"
    require_regular_file(config)
    site = json.loads(config.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields)
    if not isinstance(site, dict) or site.keys() != {"data", "vault", "operator", "dataset"}:
        raise BillingError("Check the workstation configuration.")
    if not all(isinstance(value, str) for value in site.values()) or not re.fullmatch(
        r"S-1-5-21-(?:[0-9]+-){3}[0-9]+", site["operator"]
    ):
        raise BillingError("Invalid workstation settings or operator SID.")
    root, vault, dataset = Path(site["data"]), Path(site["vault"]), UUID(site["dataset"])
    if not dataset.int:
        raise BillingError("Assign a unique dataset identifier.")
    return root, vault, dataset, site["operator"]


def preflight(admin: bool) -> tuple[Path, Path, UUID]:
    if os.name != "nt" or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise BillingError("Run on Windows with python -I -B.")
    releases = BASE_DIR.parent
    if not re.fullmatch("[A-Za-z]:", releases.drive):
        raise BillingError("Use local drive letters.")
    check_directory(releases)
    root, vault, dataset, operator = read_site(releases)
    for folder in (root, vault):
        if not re.fullmatch("[A-Za-z]:", folder.drive):
            raise BillingError("Use local drive letters.")
        check_directory(folder)
    root, vault = root.resolve(), vault.resolve()
    if root.drive.lower() == vault.drive.lower() or any(
        releases.is_relative_to(path) or path.is_relative_to(releases) for path in (root, vault)
    ):
        raise BillingError("Separate application and data locations. Use a separate backup volume.")
    check_live_folders(root / "input", root / "output")
    for folder in ("input", "output"):
        check_directory(root / folder)
    env = dict(os.environ, HBI_RELEASES=str(releases), HBI_DATA=str(root), HBI_VAULT=str(vault),
               HBI_OPERATOR=operator)
    command = [powershell(), "-NoProfile", "-NonInteractive", "-File", str(BASE_DIR / "ops/Check.ps1")]
    if admin:
        command.append("-Admin")
    result = subprocess.run(command, env=env, stderr=subprocess.PIPE, text=True)
    if result.returncode:
        for step in ("Windows identity", "NTFS storage and permissions", "Application log source", "BitLocker"):
            if f"Workstation check failed at {step}." in result.stderr:
                raise BillingError(f"Workstation check failed at {step}.")
        raise BillingError("Workstation validation failed. Check Windows PowerShell and script policy.")
    return root, vault, dataset


def database(action: str, output: Path) -> None:
    if not all(os.environ.get(key) for key in ("PGHOST", "PGUSER", "PGDATABASE")):
        raise BillingError("Configure a dedicated PostgreSQL connection.")
    os.environ["PGOPTIONS"] = "-c search_path=billing"
    from db import load_claims, query_patients

    if action == "load":
        with lock_folder(output):
            read_ledger_pair(output)
            status = load_claims.main([str(output / CONSOLIDATED_NAME)])
    else:
        status = query_patients.main([])
    if status:
        raise BillingError("Database operation failed.")


def main(arguments: list[str] | None = None) -> int:
    parser = BillingParser("Operate an installed billing workstation.")
    parser.add_argument("action", choices=(
        "self-test", "admin-check", "check", "preview", "import", "ui", "verify", "backup", "restore", "load", "count",
    ))
    parser.add_argument("--snapshot", type=UUID)
    parser.add_argument("--digest")
    args = parser.parse_args(arguments)
    action = args.action
    if action == "restore":
        if not args.snapshot or not args.digest:
            parser.error("Restore requires a snapshot ID and digest.")
    elif args.snapshot or args.digest is not None:
        parser.error("Unexpected restore options.")
    try:
        if action == "self-test":
            self_test()
            return 0
        root, vault, dataset = preflight(action == "admin-check")
        if action == "admin-check":
            return 0
        inputs, outputs = root / "input", root / "output"
        audit = event_log(dataset)
        with audited(audit, action):
            if action == "check":
                print("Operator identity and permissions checked. Verify both events in the protected log.")
            elif action == "ui":
                try:
                    page = server.PageServer(server.DEFAULT_PORT, inputs, outputs)
                except OSError as exc:
                    raise BillingError(
                        f"Port {server.DEFAULT_PORT} is unavailable. Close any other billing page and try again."
                    ) from exc
                with page:
                    page.audit = audit
                    page.open_browser()
                    try:
                        page.serve_forever()
                    except KeyboardInterrupt:
                        print("Waiting for requests to finish.")
                if page.audit_failed:
                    raise BillingError("Verify the last batch and restore logging before restarting.")
            elif action in ("import", "preview"):
                logging.basicConfig(level=logging.INFO, format="%(message)s")
                run_pipeline(inputs, outputs, dry_run=action == "preview")
            elif action == "verify":
                if check_recovery(inputs, outputs):
                    raise BillingError("Review the interrupted batch before continuing.")
            elif action == "backup":
                identifier = uuid4()
                digest = backup(root, vault / str(identifier), str(dataset))
                print(f"Snapshot {identifier} SHA256 {digest}")
            elif action == "restore":
                target = root / f"restore-{uuid4()}"
                restore(vault / str(args.snapshot), target, str(dataset), args.digest)
                print(f"Verified recovery copy in {target.name}. Live directories unchanged.")
            else:
                database(action, outputs)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        return report_error(exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
