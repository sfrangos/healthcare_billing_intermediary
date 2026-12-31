"""Only the reviewed synthetic inputs may be published in the demo or tracked reports."""

import hashlib
from pathlib import Path

from etl.diagnostics import BillingError
from etl.paths import SAMPLE_BILLING_FILE, SAMPLE_INPUT_FOLDER, require_regular_file

# Normalize line endings so Windows and Unix checkouts use the same fingerprints.
SAMPLE_HASHES = {
    "medical_billing_entries_NPI-1376592048_20260219_035018.json": "287c55446874b034904a09353f85092939057a9b01892cdc5cdeea5949911596",
    "medical_billing_entries_NPI-1376592048_20260219_040000.json": "1969639e838600bf6e33e53baeccf0ab1b97dddabf9bbef3361340a232e7b393",
    "medical_billing_entries_NPI-1376592048_20260219_041831.json": "8369acdcb43f22ab7c5e3b0db81fecbaf9356aa96abd6fbdf4adedd569ed5000",
    "medical_billing_entries_NPI-1376592048_20260219_050500.json": "04c4410636fbe2a8a5d7e46ff9acb44ffbd1d3dc7e20760ede71f2eabe40b368",
    "medical_billing_entries_NPI-2489013576_20260219_042845.json": "e5eb7a7a0062aa72de9d43afb35260766166e375e69150a008592abd8ed8d6a4",
    "medical_billing_entries_NPI-2489013576_20260219_050600.json": "6e1b12771df2b5c2a013a2bdc726263f0d07ea8a705e9a595485a6fbf5408803",
    "sample_billing_file.json": "a94b8c89352ed2cfeeea0d1831e80a0973750d270cbca0f9f1bdfb2c64c90190",
}
SAMPLE_INPUT_NAMES = SAMPLE_HASHES.keys() - {SAMPLE_BILLING_FILE.name}


def read_sample(path: Path) -> bytes:
    require_regular_file(path)
    if path.resolve() != path or not path.is_file():
        raise BillingError("Restore the bundled sample files before using the demo.")
    data = path.read_bytes()
    if hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest() != SAMPLE_HASHES.get(path.name):
        raise BillingError("The demo only accepts the original synthetic sample files.")
    return data


def read_input(path: Path) -> str:
    if path.parent == SAMPLE_INPUT_FOLDER or path == SAMPLE_BILLING_FILE:
        return read_sample(path).decode("utf-8-sig")
    return path.read_text(encoding="utf-8-sig")
