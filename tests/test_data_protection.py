import subprocess

import pytest

from etl.paths import BASE_DIR


def is_ignored(path: str) -> bool:
    result = subprocess.run(["git", "check-ignore", "-q", "--no-index", path], cwd=BASE_DIR, check=False)
    if result.returncode > 1:
        pytest.skip("not a Git checkout")
    return result.returncode == 0


@pytest.mark.parametrize(
    "path",
    [
        "billing_input_files/claims.json",
        "billing_input_files/claims.json.processed",
        "billing_input_files/march/claims.csv",
        "billing_output_files/medical_billing_consolidated.json",
    ],
)
def test_git_ignores_real_data(path: str) -> None:
    assert is_ignored(path)


def test_git_keeps_the_folders_and_samples() -> None:
    assert not is_ignored("billing_input_files/.gitkeep")
    assert not is_ignored("sample_data/input/claims.json")
