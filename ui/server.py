"""A small web page for adding billing files and seeing the results. It answers only to this computer."""

import base64
import json
import logging
import re
import tempfile
import threading
import webbrowser
from collections import Counter
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from etl.build_billing_summary import summarize
from etl.build_patient_claims_view import group_by_patient
from etl.etl_merge_medical_billing import processed_path
from etl.json_files import read_rows
from etl.money import add_up
from etl.paths import CONSOLIDATED_NAME, ERROR_NAME, PATIENT_VIEW_NAME, SAMPLE_BILLING_FILE, SUMMARY_NAME
from etl.pipeline import run_pipeline

logger = logging.getLogger(__name__)

DEFAULT_PORT = 8765
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
UI_FOLDER = Path(__file__).parent
PAGE_FILES = {
    "/": (UI_FOLDER / "index.html", "text/html; charset=utf-8"),
    "/app.js": (UI_FOLDER / "app.js", "text/javascript; charset=utf-8"),
    "/style.css": (UI_FOLDER / "style.css", "text/css; charset=utf-8"),
    "/sample_billing_file.json": (SAMPLE_BILLING_FILE, "application/json; charset=utf-8"),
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
RESULT_NAMES = (CONSOLIDATED_NAME, ERROR_NAME, PATIENT_VIEW_NAME, SUMMARY_NAME)
UNSAFE_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

CLAIM_FIELDS = (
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
    "insurance_paid",
    "patient_paid",
    "remaining_balance",
    "has_rejected_update",
)
PATIENT_FIELDS = (
    "patient_id",
    "patient_name",
    "date_of_birth",
    "total_claims",
    "total_charged",
    "total_paid",
    "total_remaining",
)


def _pick(row: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    return {field: row.get(field) for field in fields}


def read_results(output_folder: Path) -> dict[str, Any] | None:
    """Return what the page shows, or None before the first run."""
    consolidated_path = output_folder / CONSOLIDATED_NAME
    if not consolidated_path.exists():
        return None

    # The patient view and summary files can be older than the claims, so work both out again.
    claims = read_rows(consolidated_path, "consolidated_billing_entries")
    error_path = output_folder / ERROR_NAME
    rejected = read_rows(error_path, "erroneous_records") if error_path.exists() else []
    summary = summarize(claims)
    return {
        "totals": {
            **summary["totals"],
            "paid_by_insurers": add_up(claims, "insurance_paid"),
            "paid_by_patients": add_up(claims, "patient_paid"),
        },
        "claims": [_pick(claim, CLAIM_FIELDS) for claim in claims],
        "patients": [_pick(patient, PATIENT_FIELDS) for patient in group_by_patient(claims)],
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
        raise ValueError("The files could not be read. Choose them again.") from exc
    if not uploads:
        raise ValueError("Choose at least one file.")
    files: dict[str, bytes] = {}
    names: set[str] = set()
    for name, content in uploads:
        if not isinstance(name, str) or UNSAFE_NAME.search(name) or Path(name).suffix.lower() != ".json":
            raise ValueError(f"{name!r} cannot be added. The file name must end in .json.")
        # Windows treats names that differ only in case as the same file.
        if name.casefold() in names:
            raise ValueError(f"Two files are named {name}. Rename one, or add them one at a time.")
        names.add(name.casefold())
        files[name] = content
    return files


def _read_all(paths: list[Path]) -> dict[Path, bytes | None]:
    return {path: path.read_bytes() if path.exists() else None for path in paths}


def _restore(earlier: dict[Path, bytes | None]) -> None:
    """Put back the files that changed, and remove the ones that did not exist."""
    current = _read_all(list(earlier))
    for path, content in earlier.items():
        if content is None:
            path.unlink(missing_ok=True)
        elif content != current[path]:
            path.write_bytes(content)


def add_files(files: dict[str, bytes], input_folder: Path, output_folder: Path) -> dict[str, int]:
    """Save the files, process them, and return the counts. If anything fails, both folders are as before."""
    input_folder.mkdir(parents=True, exist_ok=True)
    earlier = _read_all([output_folder / name for name in RESULT_NAMES])
    saved: list[Path] = []
    try:
        for name, content in files.items():
            path = input_folder / name
            try:
                with path.open("xb") as file:
                    saved.append(path)
                    file.write(content)
            except FileExistsError as exc:
                raise ValueError(
                    f"{name} is already waiting in {input_folder.name}. Move or rename one of the two files."
                ) from exc
        earlier |= _read_all([processed_path(path) for path in saved])
        run_pipeline(input_folder, output_folder, sorted(files))
    except Exception:
        for path in saved:
            path.unlink(missing_ok=True)
        _restore(earlier)
        raise

    summary = json.loads((output_folder / CONSOLIDATED_NAME).read_text(encoding="utf-8"))["etl_summary"]
    counts: Counter[str] = Counter(files=len(files))
    for stats in summary["input_stats"]:
        for kind in ("new", "replaced", "unchanged"):
            counts[kind] += stats[f"{kind}_from_file"]
        counts["erroneous"] += stats["records_erroneous"]
    return dict(counts)


class PageServer(ThreadingHTTPServer):
    # On Windows, reusing an address would let two servers share one port.
    allow_reuse_address = False

    def __init__(self, port: int, input_folder: Path, output_folder: Path) -> None:
        super().__init__(("127.0.0.1", port), PageHandler)
        self.input_folder = input_folder
        self.output_folder = output_folder
        self.folders = {"input": str(input_folder.resolve()), "output": str(output_folder.resolve())}
        self.lock = threading.Lock()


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
        elif self.path == "/api/results":
            self._answer(lambda: {"results": read_results(self.server.output_folder)})
        elif self.path == "/api/folders":
            self._send_json(200, self.server.folders)
        elif self.path == "/api/sample":
            self._answer(lambda: {"results": sample_results()})
        else:
            self._send_json(404, {"error": "Not found."})

    def do_POST(self) -> None:
        length = self.headers.get("Content-Length", "")
        size = int(length) if length.isdecimal() else 0
        # Browsers name the page a request came from. This keeps other websites from adding files.
        if not self._is_local() or self.headers.get("Origin") != f"http://{self.headers.get('Host')}":
            self._refuse(403, "Files can only be added from this page.", size)
        elif self.path != "/api/files":
            self._refuse(404, "Not found.", size)
        elif size > MAX_UPLOAD_BYTES:
            self._refuse(413, "The files are too large to add together. Add fewer at a time.", size)
        else:
            body = self.rfile.read(size)
            self._answer(lambda: self._add_files(body))

    def _refuse(self, status: int, message: str, size: int) -> None:
        # Read past the upload first. Otherwise the connection can break before the browser sees the answer.
        while size > 0 and (chunk := self.rfile.read(min(size, 1024 * 1024))):
            size -= len(chunk)
        self._send_json(status, {"error": message})

    def _add_files(self, body: bytes) -> dict[str, Any]:
        folders = self.server.input_folder, self.server.output_folder
        added = add_files(_uploaded_files(body), *folders)
        return {"added": added, "results": read_results(self.server.output_folder)}

    def _is_local(self) -> bool:
        """Refuse other host names, so a website cannot point its own name at this page and read it."""
        port = self.server.server_address[1]
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _answer(self, action: Any) -> None:
        """Run one action at a time and send its result or its error."""
        try:
            with self.server.lock:
                answer = action()
        except (OSError, ValueError) as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception:
            logger.exception("The page could not finish a request")
            self._send_json(500, {"error": "Something went wrong. The window that started this page has the details."})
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

    def log_request(self, *_: Any) -> None:
        """Leave requests out of the log. Errors are still logged."""


def create_server(input_folder: Path, output_folder: Path, port: int) -> PageServer:
    try:
        return PageServer(port, input_folder, output_folder)
    except OSError:
        # The usual port is taken, so use any free one.
        return PageServer(0, input_folder, output_folder)


def _folders_served_at(port: int) -> Any:
    """Return the folders of a billing page that already runs on this port, or None."""
    connection = HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.request("GET", "/api/folders")
        return json.loads(connection.getresponse().read())
    except (OSError, HTTPException, ValueError):
        return None
    finally:
        connection.close()


def serve(input_folder: Path, output_folder: Path) -> None:
    server = create_server(input_folder, output_folder, DEFAULT_PORT)
    port = server.server_address[1]
    # Two pages that write to the same folders could overwrite each other's claims, so open the running one.
    if port != DEFAULT_PORT and _folders_served_at(DEFAULT_PORT) == server.folders:
        server.server_close()
        address = f"http://127.0.0.1:{DEFAULT_PORT}"
        print(f"The billing page is already open at {address}", flush=True)
        webbrowser.open(address)
        return

    address = f"http://127.0.0.1:{port}"
    print(f"The billing page is open at {address}\nTo stop it, press Ctrl+C or close this window.", flush=True)
    webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        server.server_close()
