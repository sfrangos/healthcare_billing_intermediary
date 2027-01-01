import base64
import json
import threading
from collections.abc import Iterator
from http.client import HTTPConnection
from pathlib import Path

import pytest

import main
from etl.etl_merge_medical_billing import build_consolidated, staged_consolidation
from tests.helpers import read, write_rmg_file
from ui import server as ui_server


# Large enough that a server that stops reading breaks the connection before its answer arrives.
LARGE_FILE = b" " * 5_000_000


class Page:
    """The running page, with folders of its own."""

    def __init__(self, root: Path) -> None:
        self.inputs = root / "in"
        self.outputs = root / "out"
        self.drafts = root / "drafts"
        self.drafts.mkdir()
        self.server = ui_server.create_server(self.inputs, self.outputs, port=0)
        self.port = self.server.server_address[1]
        self.origin = f"http://127.0.0.1:{self.port}"
        self.token = ""

    def exchange(self, ticket: str) -> None:
        status, body, _ = self.request("POST", "/api/launch", "", Origin=self.origin, Authorization=f"Bearer {ticket}")
        assert status == 200
        self.token = json.loads(body)["token"]

    def request(self, method: str, path: str, body: str | None = None, **headers: str) -> tuple[int, str, dict]:
        # Security software can hold up the first connections of a new program for several seconds.
        connection = HTTPConnection("127.0.0.1", self.port, timeout=45)
        try:
            headers.setdefault("Authorization", f"Bearer {self.token}")
            connection.request(method, path, body, {name.replace("_", "-"): value for name, value in headers.items()})
            response = connection.getresponse()
            return response.status, response.read().decode("utf-8"), dict(response.getheaders())
        finally:
            connection.close()

    def get(self, path: str) -> dict:
        status, text, _ = self.request("GET", path)
        assert status == 200, text
        return json.loads(text)

    def send(self, *files: tuple[str, bytes], origin: str | None = None) -> tuple[int, dict]:
        body = {"files": [{"name": name, "content": base64.b64encode(data).decode()} for name, data in files]}
        status, text, _ = self.request("POST", "/api/files", json.dumps(body), Origin=origin or self.origin)
        return status, json.loads(text)

    def claims_file(self, *entries: dict) -> bytes:
        path = self.drafts / "draft.json"
        write_rmg_file(path, *entries)
        return path.read_bytes()

    def file_contents(self) -> dict[str, bytes]:
        folders = [folder for folder in (self.inputs, self.outputs) if folder.exists()]
        return {path.name: path.read_bytes() for folder in folders for path in folder.iterdir()}

    def input_names(self) -> list[str]:
        return sorted(path.name for path in self.inputs.iterdir()) if self.inputs.exists() else []


@pytest.fixture
def page(tmp_path: Path) -> Iterator[Page]:
    page = Page(tmp_path)
    thread = threading.Thread(target=page.server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    try:
        page.exchange(page.server.begin_launch())
        yield page
    finally:
        page.server.shutdown()
        page.server.server_close()
        thread.join()


def test_page_and_its_files_are_served(page: Page) -> None:
    for path, kind in (("/", "text/html"), ("/app.js", "text/javascript"), ("/style.css", "text/css")):
        status, text, headers = page.request("GET", path)
        assert status == 200 and text
        assert headers["Content-Type"].startswith(kind)
        assert headers["Cache-Control"] == "no-store"
        assert "default-src 'none'" in headers["Content-Security-Policy"]


@pytest.mark.parametrize("path", ["/main.py", "/../main.py", "/server.py", "/api/nope"])
def test_other_files_are_not_served(page: Page, path: str) -> None:
    assert page.request("GET", path)[0] == 404


def test_no_results_before_the_first_file(page: Page) -> None:
    assert page.get("/api/results") == {"results": None}


def test_added_file_is_processed_and_shown(page: Page) -> None:
    data = page.claims_file({}, {"claim_lifecycle_id": "CLM-2", "patient_id": None})
    status, answer = page.send(("claims.json", data))
    assert status == 200, answer
    assert answer["added"] == {"files": 1, "new": 1, "replaced": 0, "unchanged": 0, "erroneous": 1}
    results = answer["results"]
    assert [claim["patient_name"] for claim in results["claims"]] == ["James Carter"]
    assert results["totals"]["remaining"] == 175.0
    assert [patient["total_remaining"] for patient in results["patients"]] == [175.0]
    assert results["rejected"][0]["errors"] == ["Missing required patient identifier (patient_id/member_id)."]
    assert page.input_names() == ["claims.json.processed"]
    assert page.get("/api/results")["results"] == results


def test_totals_split_what_insurers_and_patients_paid(page: Page) -> None:
    paid = {"insurance_paid": 100.0, "patient_paid": 25.0, "remaining_balance": 50.0}
    totals = page.send(("a.json", page.claims_file(paid)))[1]["results"]["totals"]
    assert (totals["paid_by_insurers"], totals["paid_by_patients"], totals["remaining"]) == (100.0, 25.0, 50.0)


def test_later_files_add_to_earlier_claims(page: Page) -> None:
    page.send(("a.json", page.claims_file({})))
    _, answer = page.send(("b.json", page.claims_file({"claim_lifecycle_id": "CLM-2"})))
    assert len(answer["results"]["claims"]) == 2


def test_only_the_added_files_are_processed(page: Page) -> None:
    page.inputs.mkdir()
    write_rmg_file(page.inputs / "waiting.json", {"claim_lifecycle_id": "CLM-WAITING"})
    _, answer = page.send(("a.json", page.claims_file({})))
    assert len(answer["results"]["claims"]) == 1
    assert page.input_names() == ["a.json.processed", "waiting.json"]


def test_bad_file_changes_nothing_and_leaves_no_copy(page: Page) -> None:
    page.send(("a.json", page.claims_file({})))
    before = page.get("/api/results")
    good = page.claims_file({"claim_lifecycle_id": "CLM-2"})
    status, answer = page.send(("b.json", good), ("c.json", b"{broken"))
    assert status == 400 and "c.json" in answer["error"]
    assert page.input_names() == ["a.json.processed"]
    assert page.get("/api/results") == before


@pytest.mark.parametrize(
    "step",
    ["etl.etl_merge_medical_billing._mark_processed", "etl.pipeline.build_patient_view", "etl.pipeline.build_billing_summary"],
)
def test_failure_after_saving_restores_the_earlier_results(page: Page, monkeypatch: pytest.MonkeyPatch, step: str) -> None:
    def fail(*_: object) -> None:
        raise PermissionError("The file is open in another program")

    first = page.claims_file({})
    page.send(("a.json", first))
    before = page.file_contents()
    with monkeypatch.context() as patch:
        patch.setattr(step, fail)
        # a.json is the same file again, so its earlier copy must survive.
        status, _ = page.send(("a.json", first), ("b.json", page.claims_file({"claim_lifecycle_id": "CLM-2"})))
    assert status == 400
    assert page.file_contents() == before


def test_failed_first_file_leaves_nothing_behind(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object) -> None:
        raise PermissionError("The file is open in another program")

    monkeypatch.setattr("etl.pipeline.build_billing_summary", fail)
    assert page.send(("a.json", page.claims_file({})))[0] == 400
    assert page.file_contents() == {}
    assert page.get("/api/results") == {"results": None}


@pytest.mark.parametrize("second", ["claims.json", "Claims.JSON"])
def test_two_files_with_one_name_are_refused(page: Page, second: str) -> None:
    other = page.claims_file({"claim_lifecycle_id": "CLM-2"})
    status, answer = page.send(("claims.json", page.claims_file({})), (second, other))
    assert status == 400 and f"Two files are named {second}" in answer["error"]
    assert page.input_names() == []


def test_file_already_waiting_is_not_overwritten(page: Page) -> None:
    page.inputs.mkdir()
    (page.inputs / "b.json").write_text("mine", encoding="utf-8")
    status, answer = page.send(("a.json", page.claims_file({})), ("b.json", page.claims_file({})))
    assert status == 400 and "b.json" in answer["error"]
    assert (page.inputs / "b.json").read_text(encoding="utf-8") == "mine"
    assert page.input_names() == ["b.json"]


@pytest.mark.parametrize("name", ["../a.json", "..\\a.json", "C:a.json", "a.json:x.json", "/a.json", "CON.json", "LPT1.data.json", "a.txt", ".json", "", "a\n.json"])
def test_unsafe_file_names_are_refused(page: Page, name: str) -> None:
    status, _ = page.send((name, page.claims_file({})))
    assert status == 400
    assert page.input_names() == []
    assert not (page.inputs.parent / "a.json").exists()


@pytest.mark.parametrize("body", ["", "[]", "{}", '{"files": []}', '{"files": [1]}', '{"files": [{"name": "a.json", "content": "*"}]}'])
def test_malformed_requests_are_refused(page: Page, body: str) -> None:
    status, text, _ = page.request("POST", "/api/files", body, Origin=page.origin)
    assert status == 400 and json.loads(text)["error"]


def test_other_websites_cannot_add_files(page: Page) -> None:
    assert page.send(("a.json", LARGE_FILE), origin="http://evil.example")[0] == 403
    assert page.request("POST", "/api/files", "{}")[0] == 403
    assert page.input_names() == []


def test_other_host_names_cannot_read_results(page: Page) -> None:
    assert page.request("GET", "/api/results", Host=f"evil.example:{page.port}")[0] == 403
    assert page.request("GET", "/api/results", Host=f"localhost:{page.port}")[0] == 200


def test_page_answers_only_this_computer(page: Page) -> None:
    assert page.server.server_address[0] == "127.0.0.1"


def test_large_file_is_added(page: Page) -> None:
    status, answer = page.send(("a.json", page.claims_file({}) + LARGE_FILE))
    assert status == 200 and answer["added"]["new"] == 1


def test_oversized_upload_is_refused(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ui_server, "MAX_UPLOAD_BYTES", 10)
    status, answer = page.send(("a.json", LARGE_FILE))
    assert status == 413 and "too large" in answer["error"]


def test_sample_changes_no_files(page: Page) -> None:
    results = page.get("/api/sample")["results"]
    assert (len(results["claims"]), len(results["patients"]), len(results["rejected"])) == (12, 10, 2)
    assert results["totals"] == {
        "claims": 12, "charged": 2486, "adjustments": 0, "write_offs": 0, "net_charged": 2486,
        "refunded": 0, "net_paid": 1698.55, "credits": 0, "net_from_insurers": 1357.55, "net_from_patients": 341,
        "paid": 1698.55, "remaining": 787.45, "paid_by_insurers": 1357.55, "paid_by_patients": 341,
    }
    assert not page.inputs.exists() and not page.outputs.exists()
    assert page.get("/api/results") == {"results": None}


def test_downloaded_sample_can_be_added(page: Page) -> None:
    status, text, headers = page.request("GET", "/sample_billing_file.json")
    assert status == 200 and headers["Content-Type"].startswith("application/json")
    status, answer = page.send(("sample_billing_file.json", text.encode()))
    assert status == 200, answer
    assert answer["results"] == page.get("/api/sample")["results"]


def test_damaged_results_are_reported(page: Page) -> None:
    page.outputs.mkdir()
    (page.outputs / "medical_billing_consolidated.json").write_text("{broken", encoding="utf-8")
    status, text, _ = page.request("GET", "/api/results")
    assert status == 400 and "medical_billing_consolidated.json" in json.loads(text)["error"]


def test_results_from_the_command_line_are_shown(page: Page) -> None:
    page.inputs.mkdir()
    write_rmg_file(page.inputs / "a.json", {})
    assert main.main(["--input", str(page.inputs), "--output", str(page.outputs)]) == 0
    assert len(page.get("/api/results")["results"]["claims"]) == 1
    assert read(page.outputs / "medical_billing_summary.json")["totals"]["claims"] == 1


def test_totals_match_the_claims_after_running_one_step(page: Page) -> None:
    page.send(("a.json", page.claims_file({})))
    write_rmg_file(page.inputs / "b.json", {"claim_lifecycle_id": "CLM-2"})
    build_consolidated(page.inputs, page.outputs)
    results = page.get("/api/results")["results"]
    assert results["totals"]["claims"] == results["patients"][0]["total_claims"] == len(results["claims"]) == 2


def test_claims_carry_what_identifies_their_patient(page: Page) -> None:
    results = page.send(("a.json", page.claims_file({})))[1]["results"]
    claim, patient = results["claims"][0], results["patients"][0]
    for field in ("patient_id", "patient_name", "date_of_birth"):
        assert claim[field] == patient[field]


@pytest.fixture
def opened(page: Page, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The addresses that serve() opens while the page already runs on the usual port."""
    addresses: list[str] = []
    monkeypatch.setattr(ui_server, "DEFAULT_PORT", page.port)
    monkeypatch.setattr(ui_server, "DATA_ROOT", page.drafts)
    monkeypatch.setattr(ui_server.webbrowser, "open", addresses.append)
    monkeypatch.setattr(ui_server.PageServer, "serve_forever", lambda _: None)
    return addresses


def test_starting_the_page_twice_opens_the_running_one(page: Page, opened: list[str]) -> None:
    ui_server.serve(page.inputs, page.outputs)
    assert opened == [f"{page.origin}/#{page.server.ticket}"]
    page.exchange(page.server.ticket)
    assert page.get("/api/results") == {"results": None}
    assert not list(page.drafts.glob(".reopen-*"))


def test_page_for_other_folders_gets_its_own_address(page: Page, opened: list[str], tmp_path: Path) -> None:
    ui_server.serve(tmp_path / "other", page.outputs)
    assert len(opened) == 1 and not opened[0].startswith(page.origin + "/")


def test_ui_option_starts_the_page(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    started = []
    monkeypatch.setattr(ui_server, "serve", lambda *folders: started.append(folders))
    assert main.main(["--ui", "--input", str(tmp_path / "in"), "--output", str(tmp_path / "out")]) == 0
    assert started == [(tmp_path / "in", tmp_path / "out")]


@pytest.mark.parametrize("option", ["--sample", "--dry-run", "--rebuild"])
def test_ui_option_cannot_be_combined_with_run_options(option: str) -> None:
    with pytest.raises(SystemExit) as stop:
        main.main(["--ui", option])
    assert stop.value.code == 2


@pytest.mark.parametrize("shared", ["inputs", "outputs"])
def test_overlapping_browser_and_cli_writes_are_refused(page: Page, shared: str, tmp_path: Path) -> None:
    inputs = page.inputs if shared == "inputs" else tmp_path / "other-inputs"
    outputs = page.outputs if shared == "outputs" else tmp_path / "other-outputs"
    inputs.mkdir()
    write_rmg_file(inputs / "cli.json", {})
    with staged_consolidation(inputs, outputs):
        status, answer = page.send(("page.json", page.claims_file({"claim_lifecycle_id": "other"})))
        assert status == 400 and "Another billing run" in answer["error"]
        assert not (page.inputs / "page.json").exists()
    assert (inputs / "cli.json.processed").exists()
    assert page.send(("page.json", page.claims_file({"claim_lifecycle_id": "other"})))[0] == 200


def test_large_patient_ids_survive_browser_number_precision(page: Page) -> None:
    rows = [
        {"claim_lifecycle_id": str(i), "patient_id": patient_id}
        for i, patient_id in enumerate([2**53, 2**53 + 1, str(2**53)])
    ]
    _, answer = page.send(("claims.json", page.claims_file(*rows)))
    results = answer["results"]
    assert [c["patient_id"] for c in results["claims"]] == [str(r["patient_id"]) for r in rows]
    assert len({c["patient_index"] for c in results["claims"]}) == 3
    for claim in results["claims"]:
        assert results["patients"][claim["patient_index"]]["patient_id"] == claim["patient_id"]


def test_large_rejected_record_ids_survive_browser_number_precision(page: Page) -> None:
    _, answer = page.send(("claims.json", page.claims_file({"entry_id": 2**53 + 1, "cpt_code": "bad"})))
    assert answer["results"]["rejected"][0]["record_id"] == str(2**53 + 1)


@pytest.mark.parametrize("auth", ["", "Bearer incorrect"])
def test_session_required_for_results_and_uploads(page: Page, auth: str) -> None:
    assert page.send(("a.json", page.claims_file({})))[0] == 200
    before = page.file_contents()
    for path in ("/api/results", "/api/session", "/api/sample", "/api/folders"):
        status, body, headers = page.request("GET", path, Authorization=auth)
        assert status == 403 and headers["Cache-Control"] == "no-store"
        assert "James Carter" not in body and str(page.outputs) not in body
    status, _, _ = page.request("POST", "/api/files", "{}", Origin=page.origin, Authorization=auth)
    assert status == 403
    assert page.file_contents() == before


def test_public_assets_and_launch_output_do_not_expose_credentials(
    page: Page, opened: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    previous = page.token
    ui_server.serve(page.inputs, page.outputs)
    ticket = page.server.ticket
    page.exchange(ticket)
    assert page.token != previous
    assert page.request("GET", "/api/results", Authorization=f"Bearer {previous}")[0] == 403
    assert page.request("GET", "/api/folders")[0] == 404
    captured = capsys.readouterr()
    for path in ("/", "/app.js", "/style.css"):
        _, body, _ = page.request("GET", path, Authorization="")
        for secret in (previous, ticket, page.token):
            assert secret not in body + captured.out + captured.err


def test_expired_or_locked_session_cannot_be_reused(page: Page) -> None:
    assert page.request("POST", "/api/lock", "", Origin=page.origin)[0] == 200
    assert page.request("GET", "/api/results")[0] == 403
    assert page.send(("bad.json", page.claims_file({})))[0] == 403
    assert page.input_names() == []


def test_inactive_session_expires(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ui_server.time, "monotonic", lambda: page.server.expires + 1)
    assert page.request("GET", "/api/results")[0] == 403


def test_reopen_requires_local_launcher(page: Page, opened: list[str]) -> None:
    status, _, _ = page.request("POST", "/api/reopen", "", Authorization="", X_Billing_Launch="0" * 64)
    assert status == 403 and opened == []


@pytest.mark.parametrize("error", [RuntimeError, ValueError])
def test_unexpected_failure_does_not_disclose_patient_data(
    page: Page, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, error: type[Exception]
) -> None:
    def fail(path: Path) -> None:
        raise error("James Carter 1984-03-12")

    monkeypatch.setattr(ui_server, "read_results", fail)
    status, body, _ = page.request("GET", "/api/results")
    assert status == 500 and "James Carter" not in body + caplog.text


def test_launch_ticket_is_single_use_and_cannot_read_data(page: Page) -> None:
    ticket = page.server.begin_launch()
    header = f"Bearer {ticket}"
    assert page.request("GET", "/api/results", Authorization=header)[0] == 403
    assert page.request("POST", "/api/launch", "", Authorization=header)[0] == 403
    page.exchange(ticket)
    assert page.token != ticket
    assert page.request("POST", "/api/launch", "", Origin=page.origin, Authorization=header)[0] == 403
    assert page.get("/api/session") == {"active": True}


def test_expired_launch_ticket_is_refused(page: Page) -> None:
    ticket = page.server.begin_launch()
    page.server.expires = 0
    status, body, _ = page.request("POST", "/api/launch", "", Origin=page.origin, Authorization=f"Bearer {ticket}")
    assert status == 403 and ticket not in body


def test_polling_does_not_extend_idle_expiry_or_restore_revoked_session(page: Page) -> None:
    page.server.expires -= 60
    expiry = page.server.expires
    assert page.get("/api/session") == {"active": True}
    assert page.server.expires == expiry
    assert page.request("GET", "/api/session", X_Billing_Active="1")[0] == 200
    assert page.server.expires > expiry
    page.server.begin_launch()
    assert page.request("GET", "/api/session", X_Billing_Active="1")[0] == 403


def test_replaced_download_is_never_served(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    replacement = page.drafts / "sample_billing_file.json"
    replacement.write_bytes(b"synthetic-private-marker")
    monkeypatch.setattr(ui_server, "SAMPLE_BILLING_FILE", replacement)
    status, body, _ = page.request("GET", "/sample_billing_file.json", Authorization="")
    assert status == 404 and "synthetic-private-marker" not in body


def test_linked_download_is_refused_even_with_correct_contents(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    original = page.drafts / "original"
    original.write_bytes(ui_server.SAMPLE_BILLING_FILE.read_bytes())
    linked = page.drafts / "sample_billing_file.json"
    linked.hardlink_to(original)
    monkeypatch.setattr(ui_server, "SAMPLE_BILLING_FILE", linked)
    assert page.request("GET", "/sample_billing_file.json", Authorization="")[0] == 404


def test_write_offs_and_adjustments_are_separate_from_payments(page: Page) -> None:
    row = {"adjustment_amount": -5, "write_off_amount": 10, "insurance_due": 115,
           "insurance_paid": 100, "patient_paid": 10, "remaining_balance": 50}
    status, answer = page.send(("adjusted.json", page.claims_file(row)))
    assert status == 200
    results = answer["results"]
    assert page.get("/api/results")["results"] == results
    claim, = results["claims"]
    assert (claim["adjustment_amount"], claim["write_off_amount"], claim["net_charge"]) == (-5, 10, 160)
    patient, = results["patients"]
    assert (patient["total_adjustments"], patient["total_write_offs"], patient["total_net_charged"]) == (-5, 10, 160)
    for totals in (results["totals"], results["by_provider"][0], results["by_payer"][0]):
        assert (totals["adjustments"], totals["write_offs"], totals["net_charged"]) == (-5, 10, 160)
        assert (totals["charged"], totals["paid"], totals["remaining"]) == (175, 110, 50)


def test_full_write_off_after_payment_shows_a_credit(page: Page) -> None:
    row = {"write_off_amount": 175, "insurance_due": 0, "patient_responsibility": 0,
           "patient_paid": 50, "remaining_balance": -50, "payment_status": "Complete"}
    status, answer = page.send(("credit.json", page.claims_file(row)))
    assert status == 200
    totals = answer["results"]["totals"]
    assert (totals["net_charged"], totals["paid"], totals["remaining"]) == (0, 50, -50)


def test_claim_status_shows_last_valid_payment_after_bad_update(page: Page) -> None:
    row = {"payment_status": "partially PAID", "insurance_paid": 100, "remaining_balance": 75}
    status, answer = page.send(("first.json", page.claims_file(row)))
    assert status == 200
    assert answer["results"]["claims"][0]["payment_status"] == "Partially Paid"
    _, update = page.send(("update.json", page.claims_file({**row, "payment_status": "Paid"})))
    result = update["results"]
    assert result["claims"][0]["has_rejected_update"]
    assert result["claims"][0]["payment_status"] == "Partially Paid"
    assert "Paid" in result["rejected"][0]["errors"][0]
    assert result["totals"] == answer["results"]["totals"]
    assert page.get("/api/results")["results"] == result


def test_refunds_and_credits_are_visible_alongside_unpaid_claims(page: Page) -> None:
    row = {"insurance_paid": 140, "patient_paid": 50, "insurance_refund": 4,
           "patient_refund": 3, "remaining_balance": -8, "payment_status": "Overpaid"}
    status, answer = page.send(("a.json", page.claims_file(row, {"claim_lifecycle_id": "debt"})))
    assert status == 200
    results = answer["results"]
    assert page.get("/api/results")["results"] == results
    claim = results["claims"][0]
    assert (claim["insurance_refund"], claim["patient_refund"], claim["net_paid"], claim["credit"]) == (4, 3, 183, 8)
    patient, = results["patients"]
    assert (patient["total_refunded"], patient["total_net_paid"], patient["total_credits"]) == (7, 183, 8)
    assert results["totals"]["net_from_insurers"] == 136
    assert results["totals"]["net_from_patients"] == 47
    for group in (results["totals"], results["by_payer"][0], results["by_provider"][0]):
        assert (group["paid"], group["refunded"], group["net_paid"], group["credits"], group["remaining"]) == (
            190, 7, 183, 8, 167,
        )


def test_reported_credit_can_differ_from_calculated_credit_by_one_cent(page: Page) -> None:
    row = {"insurance_paid": 130, "patient_paid": 45, "payment_status": "Complete", "remaining_balance": -0.01}
    _, answer = page.send(("a.json", page.claims_file(row)))
    claim, = answer["results"]["claims"]
    assert (claim["credit"], claim["remaining_balance"], claim["balance_difference"]) == (0, -0.01, -0.01)


def test_history_survives_reload_without_old_patient_details(page: Page) -> None:
    first = {"patient_name": "Old Name", "patient_paid": 5, "remaining_balance": 170}
    update = {"patient_paid": 3, "remaining_balance": 172}
    status, answer = page.send(("a.json", page.claims_file(first)), ("b.json", page.claims_file(update)))
    assert status == 200
    results = answer["results"]
    assert page.get("/api/results")["results"] == results
    assert "Old Name" not in json.dumps(results)
    claim, = results["claims"]
    assert [(e["source_file"], e["amount"]) for e in claim["payment_history"]] == [("a.json", 5), ("b.json", -2)]
    assert results["totals"]["net_paid"] == 3


def test_transaction_dates_and_references_survive_reload(page: Page) -> None:
    row = {"patient_paid": 15, "remaining_balance": 160, "patient_payment_date": "2026-01-21",
           "patient_payment_reference": "0005-<check>"}
    status, answer = page.send(("first.json", page.claims_file(row)))
    assert status == 200
    results = answer["results"]
    entry, = results["claims"][0]["payment_history"]
    assert (entry["transaction_date"], entry["reference"]) == ("2026-01-21", "0005-<check>")
    assert page.get("/api/results")["results"] == results
    bad = {**row, "patient_payment_reference": "secret\nreference"}
    _, answer = page.send(("bad.json", page.claims_file(bad)))
    assert "secret" not in json.dumps(answer)
    assert answer["results"]["claims"][0]["payment_history"] == [entry]


def test_methods_survive_reload_without_exposing_rejected_values(page: Page) -> None:
    row = {"insurance_paid": 140, "patient_paid": 45, "insurance_refund": 10, "remaining_balance": 0,
           "insurance_payment_method": "ach", "insurance_refund_method": "Other"}
    status, answer = page.send(("payments.json", page.claims_file(row)))
    assert status == 200
    results = answer["results"]
    history = results["claims"][0]["payment_history"]
    assert [e["payment_method"] for e in history] == ["ACH", None, "Other"]
    assert page.get("/api/results")["results"] == results
    bad = {**row, "patient_payment_method": "private-value"}
    _, answer = page.send(("bad.json", page.claims_file(bad)))
    assert "private-value" not in json.dumps(answer)
    assert answer["results"]["claims"][0]["payment_history"] == history
    assert answer["results"]["totals"] == results["totals"]


def test_workstation_audits_reads_and_uploads_without_private_values(page: Page) -> None:
    events = []
    page.server.audit = lambda action, outcome: events.append((action, outcome))
    page.get("/api/results")
    page.get("/api/session")
    assert page.send(("private.json", page.claims_file({})))[0] == 200
    assert page.send(("private.json", b"invalid"))[0] == 400
    assert events == [
        ("view-results", "started"), ("view-results", "completed"),
        ("upload", "started"), ("upload", "completed"), ("upload", "started"), ("upload", "failed"),
    ]


def test_workstation_blocks_data_access_when_audit_is_down(page: Page) -> None:
    def fail(action: str, outcome: str) -> None:
        raise ui_server.AuditError("Audit unavailable")

    page.server.audit = fail
    assert page.send(("private.json", page.claims_file({})))[0] == 503
    assert page.request("GET", "/api/results")[0] == 503
    assert page.file_contents() == {}


def test_failed_completion_event_stops_further_uploads(page: Page) -> None:
    def fail_after_commit(action: str, outcome: str) -> None:
        if outcome == "completed":
            raise ui_server.AuditError("Verify the last batch.")

    page.server.audit = fail_after_commit
    status, answer = page.send(("one.json", page.claims_file({})))
    assert status == 503 and "Verify" in answer["error"]
    assert page.input_names() == ["one.json.processed"]
    before = page.file_contents()
    page.server.audit = lambda action, outcome: None
    assert page.send(("two.json", page.claims_file({})))[0] == 503
    assert page.file_contents() == before


def test_shutdown_waits_for_upload_audit(page: Page) -> None:
    entered, finish, closed = threading.Event(), threading.Event(), threading.Event()
    statuses = []

    def pause(action: str, outcome: str) -> None:
        if outcome == "completed":
            entered.set()
            finish.wait(10)

    def close() -> None:
        page.server.server_close()
        closed.set()

    page.server.audit = pause
    body = page.claims_file({})
    upload = threading.Thread(target=lambda: statuses.append(page.send(("one.json", body))[0]))
    upload.start()
    assert entered.wait(10)
    page.server.shutdown()
    closer = threading.Thread(target=close)
    closer.start()
    try:
        assert not closed.wait(0.2)
    finally:
        finish.set()
        upload.join(10)
        closer.join(10)
    assert closed.is_set() and statuses == [200]


@pytest.mark.parametrize(
    "raw_headers",
    [
        "Content-Length: \u0660\r\n",
        "Content-Length: 0\r\nContent-Length: 0\r\n",
        "Transfer-Encoding: chunked\r\nContent-Length: 0\r\n",
    ],
)
def test_invalid_post_framing_headers_are_rejected(page: Page, raw_headers: str) -> None:
    import socket

    request = (
        f"POST /api/files HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{page.port}\r\n"
        f"Origin: {page.origin}\r\n"
        f"Authorization: Bearer {page.token}\r\n"
        f"{raw_headers}"
        f"Connection: close\r\n\r\n"
    ).encode("utf-8")
    with socket.create_connection(("127.0.0.1", page.port), timeout=10) as sock:
        sock.sendall(request)
        response = b""
        while chunk := sock.recv(4096):
            response += chunk
    assert response.startswith(b"HTTP/1.0 400") or response.startswith(b"HTTP/1.1 400")


def test_reopen_rejects_future_dated_marker(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    import os
    import secrets
    import time

    monkeypatch.setattr(ui_server, "DATA_ROOT", page.drafts)
    opened: list[str] = []
    monkeypatch.setattr(ui_server.webbrowser, "open", opened.append)
    nonce = secrets.token_hex(32)
    marker = page.drafts / f".reopen-{nonce}"
    marker.write_text(json.dumps(page.server.folders), encoding="utf-8")
    future = time.time() + 60
    os.utime(marker, (future, future))
    assert not page.server.reopen(nonce)
    assert opened == []
