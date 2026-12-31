from pathlib import Path

import pytest

import main
from etl.paths import SAMPLE_INPUT_FOLDER, SAMPLE_OUTPUT_FOLDER
from tests.helpers import read, sample_row, write_rmg_file

OUTPUT_NAMES = [
    "medical_billing_consolidated.json",
    "medical_billing_erroneous.json",
    "medical_billing_patient_view.json",
    "medical_billing_summary.json",
]


@pytest.fixture
def options(tmp_path: Path) -> list[str]:
    (tmp_path / "in").mkdir()
    write_rmg_file(tmp_path / "in" / "a.json", {})
    return ["--input", str(tmp_path / "in"), "--output", str(tmp_path / "out")]


def names(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.iterdir())


def test_help_prints_usage_and_runs_nothing(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(main, "run_pipeline", lambda *args, **kwargs: pytest.fail("pipeline ran"))
    with pytest.raises(SystemExit) as stop:
        main.main(["--help"])
    assert stop.value.code == 0
    assert "--dry-run" in capsys.readouterr().out


def test_run_writes_all_outputs_to_the_chosen_folder(options: list[str], tmp_path: Path) -> None:
    assert main.main(options) == 0
    assert names(tmp_path / "out") == OUTPUT_NAMES
    assert names(tmp_path / "in") == ["a.json.processed"]


def test_dry_run_reports_counts_and_changes_nothing(
    options: list[str], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("INFO"):
        assert main.main([*options, "--dry-run"]) == 0
    assert "1 consolidated, 0 erroneous" in caplog.text
    assert names(tmp_path) == ["in"]
    assert names(tmp_path / "in") == ["a.json"]


def test_error_is_one_line_with_a_failing_exit_code(
    options: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "in" / "a.json").unlink()
    assert main.main(options) == 1
    err = [line for line in capsys.readouterr().err.splitlines() if line.startswith("Error:")]
    assert len(err) == 1 and "No JSON input files found" in err[0]


def test_missing_input_folder_is_reported(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main.main(["--input", str(tmp_path / "nope"), "--output", str(tmp_path / "out")]) == 1
    assert "Input folder not found" in capsys.readouterr().err


def test_rebuild_starts_over(options: list[str], tmp_path: Path) -> None:
    main.main(options)
    write_rmg_file(tmp_path / "in" / "b.json", {"claim_lifecycle_id": "CLM-2"})
    assert main.main([*options, "--rebuild"]) == 0
    claims = read(tmp_path / "out" / OUTPUT_NAMES[0])["consolidated_billing_entries"]
    assert [claim["claim_lifecycle_id"] for claim in claims] == ["CLM-2"]


def test_sample_run_is_repeatable_and_stays_in_the_sample_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "input").mkdir()
    write_rmg_file(tmp_path / "input" / "a.json", {})
    monkeypatch.setattr(main, "SAMPLE_INPUT_FOLDER", tmp_path / "input")
    monkeypatch.setattr(main, "SAMPLE_OUTPUT_FOLDER", tmp_path / "output")
    for _ in range(2):
        assert main.main(["--sample"]) == 0
        assert names(tmp_path / "input") == ["a.json"]
        claims = read(tmp_path / "output" / OUTPUT_NAMES[0])["consolidated_billing_entries"]
        assert [(c["claim_lifecycle_id"], c["record_version"]) for c in claims] == [(sample_row()["claim_lifecycle_id"], 1)]


def test_sample_cannot_be_combined_with_folders(options: list[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        main.main(["--sample", *options])
    assert stop.value.code == 2


@pytest.mark.parametrize("fail_at", [1, 2, 3, 4])
def test_partial_publish_restores_all_outputs(
    options: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail_at: int
) -> None:
    assert main.main(options) == 0
    output = tmp_path / "out"
    before = {p.name: p.read_bytes() for p in output.iterdir()}
    write_rmg_file(tmp_path / "in" / "b.json", {"patient_id": None})
    replace = Path.replace
    published = 0

    def fail_one_write(self: Path, target: Path) -> Path:
        nonlocal published
        if target.parent == output and self.parent.name.startswith(".billing-stage-"):
            published += 1
            if published == fail_at:
                raise PermissionError("report is locked")
        return replace(self, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", fail_one_write)
        assert main.main(options) == 1
    assert {p.name: p.read_bytes() for p in output.iterdir()} == before
    assert names(tmp_path / "in") == ["a.json.processed", "b.json"]
    assert main.main(options) == 0


def test_archive_failure_preserves_duplicate_and_reports(
    options: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert main.main(options) == 0
    output = tmp_path / "out"
    before = {p.name: p.read_bytes() for p in output.iterdir()}
    inputs = tmp_path / "in"
    write_rmg_file(inputs / "a.json", {})
    write_rmg_file(inputs / "b.json", {"claim_lifecycle_id": "other"})
    replace = Path.replace

    def fail_last_archive(self: Path, target: Path) -> Path:
        if self == inputs / "b.json":
            raise PermissionError("locked input")
        return replace(self, target)

    monkeypatch.setattr(Path, "replace", fail_last_archive)
    assert main.main(options) == 1
    assert {p.name: p.read_bytes() for p in output.iterdir()} == before
    assert names(inputs) == ["a.json", "a.json.processed", "b.json"]
    assert (inputs / "a.json").read_bytes() == (inputs / "a.json.processed").read_bytes()


def test_sample_outputs_match_documented_examples(tmp_path: Path) -> None:
    main.run_pipeline(SAMPLE_INPUT_FOLDER, tmp_path, rebuild=True, keep_input=True)
    for name in OUTPUT_NAMES:
        actual = read(tmp_path / name)
        expected = read(SAMPLE_OUTPUT_FOLDER / name)
        del actual["generated_at_utc"], expected["generated_at_utc"]
        assert actual == expected, name
