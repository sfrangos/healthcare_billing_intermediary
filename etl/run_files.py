import os
import shutil
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from etl.diagnostics import BillingError


@contextmanager
def lock_folder(folder: Path) -> Iterator[None]:
    lock = folder / ".billing-lock"
    try:
        lock.mkdir()
    except FileExistsError as exc:
        raise BillingError("Another billing run is using this folder. Check .billing-lock before retrying.") from exc
    try:
        yield
    finally:
        lock.rmdir()


@contextmanager
def publish(stage: Path, output_folder: Path) -> Iterator[None]:
    """Keep backups until all reports are installed and the inputs have been archived."""
    with TemporaryDirectory(dir=output_folder, prefix=".billing-backup-") as backup, ExitStack() as undo:
        for source in stage.iterdir():
            target = output_folder / source.name
            previous = Path(backup) / source.name
            if target.exists():
                shutil.copy2(target, previous)
            source.replace(target)
            if previous.exists():
                undo.callback(previous.replace, target)
            else:
                undo.callback(target.unlink)
        yield
        undo.pop_all()


@contextmanager
def save_uploads(folder: Path, files: dict[str, bytes]) -> Iterator[None]:
    with ExitStack() as cleanup:
        for name, content in files.items():
            path = folder / name
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
                with os.fdopen(fd, "wb") as file:
                    cleanup.callback(path.unlink, missing_ok=True)
                    file.write(content)
            except FileExistsError as exc:
                raise ValueError(f"{name} is already waiting in {folder.name}. Move or rename one of the two files.") from exc
        yield
        cleanup.pop_all()
