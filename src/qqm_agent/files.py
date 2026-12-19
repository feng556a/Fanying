"""File replacement helpers for explicitly requested outputs and protected state."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def atomic_write(path: Path, data: bytes, *, replace: bool = True) -> None:
    """Stage on the destination volume, then publish atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".qqm-", suffix=".tmp", delete=False) as stream:
            staging = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if replace:
            os.replace(staging, path)
        # A new QR must not overwrite an unrelated existing file.
        elif os.name == "nt":
            os.rename(staging, path)
        else:
            os.link(staging, path)
    finally:
        if staging is not None:
            staging.unlink(missing_ok=True)
