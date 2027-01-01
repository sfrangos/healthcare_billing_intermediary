"""A small web page for adding billing files and seeing the results. It answers only to this computer."""

import base64
import json
import logging
import os
import re
import secrets
import tempfile
import threading
import time
import webbrowser
from collections import Counter
from decimal import Decimal
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from etl.audit import Audit, AuditError, audited
from etl.build_billing_summary import summarize
from etl.build_patient_claims_view import group_by_patient
from etl.diagnostics import BillingError, UploadError
from etl.etl_merge_medical_billing import read_ledger, staged_consolidation
from etl.money import add_up, net_charge, net_paid, payer_net_total
from etl.paths import (
    CONSOLIDATED_NAME, DATA_ROOT, SAMPLE_BILLING_FILE, check_live_folders, check_storage,
    private_folder, require_regular_file,
)
from etl.pipeline import build_reports, run_pipeline
from etl.samples import read_sample

logger = logging.getLogger(__name__)

DEFAULT_PORT = 8765
LAUNCH_SECONDS = 60
SESSION_SECONDS = 15 * 60
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
UI_FOLDER = Path(__file__).parent
PAGE_FILES = {
    "/": (UI_FOLDER / "index.html", "text/html; charset=utf-8"),
    "/app.js": (UI_FOLDER / "app.js", "text/javascript; charset=utf-8"),
    "/style.css": (UI_FOLDER / "style.css", "text/css; charset=utf-8"),
}
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src data:; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}
UNSAFE_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
DEVICE_NAME = re.compile(r"^(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³]) *\.", re.IGNORECASE)

CLAIM_FIELDS = (
    "internal_billing_id",
    "payment_history",
    "record_id",
    "patient_id",
    "patient_name",
    "date_of_birth",
    "service_date",
    "service_description",
    "insurance_provider",
    "provider_name",
    "payment_status",
    "charge_amount",
    "adjustment_amount",
    "write_off_amount",
    "insurance_paid",
    "patient_paid",
    "insurance_refund",
    "patient_refund",
    "remaining_balance",
    "has_rejected_update",
)
PATIENT_FIELDS = (
    "patient_id",
    "patient_name",
    "date_of_birth",
    "total_claims",
    "total_charged",
    "total_adjustments",
    "total_write_offs",
    "total_net_charged",
    "total_paid",
    "total_refunded",
    "total_net_paid",
    "total_credits",
    "total_remaining",
)


def _pick(row: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    selected = {field: row.get(field) for field in fields}
    for field, value in selected.items():
        if isinstance(value, int) and abs(value) >= 2**53:
            selected[field] = str(value)
    return selected


def _claim_result(claim: dict[str, Any], patient_index: int) -> dict[str, Any]:
    charge = net_charge(claim)
    paid = net_paid(claim)
    balance = charge - paid
    return {
        **_pick(claim, CLAIM_FIELDS),
        "net_charge": float(charge),
        "net_paid": float(paid),
        "credit": float(max(0, -balance)),
        "balance_difference": float(Decimal(str(claim["remaining_balance"])) - balance),
        "patient_index": patient_index,
    }


def read_results(output_folder: Path) -> dict[str, Any] | None:
    """Return what the page shows, or None before the first run."""
    ledger = read_ledger(output_folder)
    if ledger is None:
        return None
    claims = ledger.claims
    rejected = ledger.rejected
    summary = summarize(claims)
    patients = group_by_patient(claims)
    patient_index = {
        claim["internal_billing_id"]: index
        for index, patient in enumerate(patients)
        for claim in patient["claims"]
    }
    return {
        "totals": {
            **summary["totals"],
            "paid_by_insurers": add_up(claims, "insurance_paid"),
            "paid_by_patients": add_up(claims, "patient_paid"),
            "net_from_insurers": payer_net_total(claims, "insurance_paid", "insurance_refund"),
            "net_from_patients": payer_net_total(claims, "patient_paid", "patient_refund"),
        },
        "claims": [_claim_result(claim, patient_index[claim["internal_billing_id"]]) for claim in claims],
        "patients": [
            {**_pick(patient, PATIENT_FIELDS), "patient_index": index}
            for index, patient in enumerate(patients)
        ],
        "by_payer": summary["by_payer"],
        "by_provider": summary["by_provider"],
        "rejected": [
            {
                "record_id": entry.get("record_id"),
                "patient_name": entry["record"].get("patient_name"),
                "source_file": entry.get("source_file"),
                "errors": entry["errors"],
            }
            for entry in rejected
        ],
    }


def sample_results() -> dict[str, Any] | None:
    """Process the sample billing file in a temporary folder, so its made-up claims never join the real ones."""
    with tempfile.TemporaryDirectory() as folder:
        run_pipeline(SAMPLE_BILLING_FILE.parent, Path(folder), [SAMPLE_BILLING_FILE.name], keep_input=True)
        return read_results(Path(folder))


def _uploaded_files(body: bytes) -> dict[str, bytes]:
    try:
        entries = json.loads(body)["files"]
        uploads = [(entry["name"], base64.b64decode(entry["content"], validate=True)) for entry in entries]
    except (KeyError, TypeError, ValueError) as exc:
        raise UploadError("The files could not be read. Choose them again.") from exc
    if not uploads:
        raise UploadError("Choose at least one file.")
    files: dict[str, bytes] = {}
    names: set[str] = set()
    for name, content in uploads:
        if not isinstance(name, str) or UNSAFE_NAME.search(name) or DEVICE_NAME.match(name):
            raise UploadError("Choose a valid file name without a folder or reserved device name.")
        if Path(name).suffix.lower() != ".json":
            raise UploadError(f"{name!r} cannot be added. The file name must end in .json.")
        # Windows treats names that differ only in case as the same file.
        if name.casefold() in names:
            raise UploadError(f"Two files are named {name}. Rename one, or add them one at a time.")
        names.add(name.casefold())
        files[name] = content
    return files


def add_files(files: dict[str, bytes], input_folder: Path, output_folder: Path) -> dict[str, Any]:
    with staged_consolidation(input_folder, output_folder, uploads=files) as stage:
        assert stage is not None
        build_reports(stage)
        results = read_results(stage)
        summary = json.loads((stage / CONSOLIDATED_NAME).read_text(encoding="utf-8"))["etl_summary"]

    counts: Counter[str] = Counter(files=len(files))
    for stats in summary["input_stats"]:
        for kind in ("new", "replaced", "unchanged"):
            counts[kind] += stats[f"{kind}_from_file"]
        counts["erroneous"] += stats["records_erroneous"]
    return {"added": dict(counts), "results": results}


class PageServer(ThreadingHTTPServer):
    # On Windows, reusing an address would let two servers share one port.
    allow_reuse_address = False
    # Wait for publication and the final audit event before closing the session.
    daemon_threads = False

    def __init__(self, port: int, input_folder: Path, output_folder: Path) -> None:
        super().__init__(("127.0.0.1", port), PageHandler)
        self.audit: Audit | None = None
        self.audit_failed = False
        self.input_folder = input_folder
        self.output_folder = output_folder
        self.folders = {"input": str(input_folder.resolve()), "output": str(output_folder.resolve())}
        self.lock = threading.RLock()
        self.ticket = ""
        self.token = ""
        self.expires = 0.0

    def begin_launch(self) -> str:
        with self.lock:
            self.token = ""
            self.ticket = secrets.token_urlsafe(32)
            self.expires = time.monotonic() + LAUNCH_SECONDS
            return self.ticket

    def open_browser(self) -> None:
        address = f"http://127.0.0.1:{self.server_port}/"
        if webbrowser.open(f"{address}#{self.begin_launch()}") is False:
            print("Could not open the default browser. Check the browser settings and launch again.")

    def _matches(self, header: str, secret: str) -> bool:
        return (
            bool(secret) and time.monotonic() < self.expires and header.isascii()
            and secrets.compare_digest(header, f"Bearer {secret}")
        )

    def exchange(self, header: str) -> str | None:
        with self.lock:
            if not self._matches(header, self.ticket):
                return None
            self.ticket = ""
            self.token = secrets.token_urlsafe(32)
            self.expires = time.monotonic() + SESSION_SECONDS
            return self.token

    def authorized(self, header: str, *, renew: bool = False, revoke: bool = False) -> bool:
        with self.lock:
            if not self._matches(header, self.token):
                return False
            if revoke:
                self.token = ""
            elif renew:
                self.expires = time.monotonic() + SESSION_SECONDS
            return True

    def reopen(self, nonce: str) -> bool:
        # A second launcher proves access to this user's private directory without sending paths over HTTP.
        if not re.fullmatch(r"[0-9a-f]{64}", nonce):
            return False
        marker = DATA_ROOT / f".reopen-{nonce}"
        try:
            require_regular_file(marker)
            if not marker.exists() or abs(time.time() - marker.stat().st_mtime) > 15:
                return False
            if json.loads(marker.read_text(encoding="utf-8")) != self.folders:
                return False
            marker.unlink()
        except (OSError, ValueError):
            return False
        self.open_browser()
        return True

    def handle_error(self, request: Any, client_address: Any) -> None:
        logger.error("Billing request failed")


class PageHandler(BaseHTTPRequestHandler):
    server: PageServer
    timeout = 60  # Seconds to wait for a browser that stops sending
    # Send each part of an answer at once. After a large upload, Windows can otherwise hold back the last part.
    disable_nagle_algorithm = True

    def do_GET(self) -> None:
        if not self._is_local():
            self._send_json(403, {"error": "Open this page from the computer it runs on."})
        elif self.path in PAGE_FILES:
            path, content_type = PAGE_FILES[self.path]
            self._send(200, path.read_bytes(), content_type)
        elif self.path == "/sample_billing_file.json":
            try:
                data = read_sample(SAMPLE_BILLING_FILE)
            except (OSError, BillingError):
                self._send_json(404, {"error": "The original sample file is unavailable."})
            else:
                self._send(200, data, "application/json; charset=utf-8")
        elif self.path == "/api/results":
            self._answer(lambda: {"results": read_results(self.server.output_folder)}, event="view-results")
        elif self.path == "/api/sample":
            self._answer(lambda: {"results": sample_results()})
        elif self.path == "/api/session":
            self._answer(lambda: {"active": True}, renew=self.headers.get("X-Billing-Active") == "1")
        elif self.path.startswith("/api/") and not self._authorized():
            self._send_json(403, {"error": "Session locked. Launch the billing page again."})
        else:
            self._send_json(404, {"error": "Not found."})

    def do_POST(self) -> None:
        if self.headers.get("Transfer-Encoding") is not None:
            self._send_json(400, {"error": "Invalid request length."})
            return
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit() or len(lengths[0]) > 12:
            self._send_json(400, {"error": "Invalid request length."})
            return
        size = int(lengths[0])
        if self._is_local() and self.path == "/api/reopen" and size == 0:
            with self.server.lock:
                opened = self.server.reopen(self.headers.get("X-Billing-Launch", ""))
            self._send_json(200 if opened else 403, {"opened": opened})
            return
        # Browsers name the page a request came from. This keeps other websites from adding files.
        if not self._is_local() or self.headers.get("Origin") != f"http://{self.headers.get('Host')}":
            self._refuse(403, "Files can only be added from this page.", size)
        elif self.path == "/api/launch" and size == 0:
            token = self.server.exchange(self.headers.get("Authorization", ""))
            if token:
                self._send_json(200, {"token": token})
            else:
                self._send_json(403, {"error": "Launch expired. Start the billing page again."})
        elif not self._authorized(revoke=self.path == "/api/lock" and size == 0):
            self._refuse(403, "Session locked. Launch the billing page again.", size)
        elif self.path == "/api/lock" and size == 0:
            self._send_json(200, {"locked": True})
        elif self.path != "/api/files":
            self._refuse(404, "Not found.", size)
        elif size > MAX_UPLOAD_BYTES:
            self._refuse(413, "The files are too large to add together. Add fewer at a time.", size)
        else:
            body = self.rfile.read(size)
            self._answer(lambda: self._add_files(body), event="upload")

    def _refuse(self, status: int, message: str, size: int) -> None:
        # Read past the upload first. Otherwise the connection can break before the browser sees the answer.
        while size > 0 and (chunk := self.rfile.read(min(size, 1024 * 1024))):
            size -= len(chunk)
        self._send_json(status, {"error": message})

    def _add_files(self, body: bytes) -> dict[str, Any]:
        folders = self.server.input_folder, self.server.output_folder
        return add_files(_uploaded_files(body), *folders)

    def _authorized(self, *, renew: bool = False, revoke: bool = False) -> bool:
        return self.server.authorized(self.headers.get("Authorization", ""), renew=renew, revoke=revoke)

    def _is_local(self) -> bool:
        """Refuse other host names, so a website cannot point its own name at this page and read it."""
        port = self.server.server_address[1]
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _answer(self, action: Any, *, renew: bool = True, event: str = "") -> None:
        """Run one action at a time and send its result or its error."""
        try:
            with self.server.lock:
                if not self._authorized(renew=renew):
                    self._send_json(403, {"error": "Session locked. Launch the billing page again."})
                    return
                if self.server.audit_failed:
                    self._send_json(503, {"error": "Audit unavailable. Verify the last batch before restarting."})
                    return
                try:
                    with audited(self.server.audit if event else None, event):
                        answer = action()
                except AuditError as exc:
                    self.server.audit_failed = True
                    self._send_json(503, {"error": str(exc)})
                    return
        except OSError:
            self._send_json(400, {"error": "Cannot access billing files. Check storage and permissions."})
        except (BillingError, UploadError) as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception:
            logger.error("The page could not finish a request")
            self._send_json(500, {"error": "The billing request could not be completed."})
        else:
            self._send_json(200, answer)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        self._send(status, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8")

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        for name, value in {**HEADERS, "Content-Type": content_type, "Content-Length": str(len(body))}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: Any) -> None:
        """Request lines, including malformed ones, can contain sensitive text."""


def create_server(input_folder: Path, output_folder: Path, port: int) -> PageServer:
    check_live_folders(input_folder, output_folder)
    try:
        return PageServer(port, input_folder, output_folder)
    except OSError:
        # The usual port is taken, so use any free one.
        return PageServer(0, input_folder, output_folder)


def _reopen_running_page(folders: dict[str, str]) -> bool:
    check_storage(DATA_ROOT)
    private_folder(DATA_ROOT)
    nonce = secrets.token_hex(32)
    marker = DATA_ROOT / f".reopen-{nonce}"
    connection = HTTPConnection("127.0.0.1", DEFAULT_PORT, timeout=10)
    try:
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(folders, file)
        connection.request("POST", "/api/reopen", headers={"X-Billing-Launch": nonce})
        response = connection.getresponse()
        return response.status == 200 and not marker.exists()
    except (OSError, HTTPException):
        return False
    finally:
        connection.close()
        marker.unlink(missing_ok=True)


def serve(input_folder: Path, output_folder: Path) -> None:
    with create_server(input_folder, output_folder, DEFAULT_PORT) as server:
        if server.server_port != DEFAULT_PORT and _reopen_running_page(server.folders):
            print("Reopened the running billing page.", flush=True)
            return
        print("Opening the billing page. Press Ctrl+C to stop it.", flush=True)
        server.open_browser()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("Stopped.")
