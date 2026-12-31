from pathlib import Path

import pytest

from etl.billing_normalizers import DEFAULT_NORMALIZER_REGISTRY


@pytest.mark.parametrize(
    "content",
    [
        b'{"billing_entries": [{"patient_name": "Jos\xe9"}]}',
        b"5",
        b"[]",
        b'{"billing_entries": null}',
        b'{"provider": null, "billing_entries": [{}]}',
        b'{"billing_entries": [1]}',
    ],
    ids=["wrong encoding", "number", "list", "null entries", "null provider", "non-object entry"],
)
def test_unreadable_input_error_names_the_file(tmp_path: Path, content: bytes) -> None:
    source = tmp_path / "broken.json"
    source.write_bytes(content)
    with pytest.raises(ValueError, match="broken.json"):
        DEFAULT_NORMALIZER_REGISTRY.normalize_file_rows(source, load_order=1)


def test_input_with_byte_order_mark_is_read(tmp_path: Path) -> None:
    source = tmp_path / "bom.json"
    source.write_text('{"billing_entries": [{"entry_id": "RMG-1"}]}', encoding="utf-8-sig")
    rows = DEFAULT_NORMALIZER_REGISTRY.normalize_file_rows(source, load_order=1)
    assert rows[0]["record_id"] == "RMG-1"
