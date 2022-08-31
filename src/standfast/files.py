"""Atomic private file writing, shared by exports and documents.

Anything Standfast writes to disk for a customer or an accountant --
exports, backup manifests, generated documents -- contains pricing or
contact details, so it is ``0600``, written to a temporary sibling and
renamed into place (a crash never leaves a half-written file that
looks complete), and an existing file is refused unless overwriting
was explicit: yesterday's copy is often the only copy.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

from standfast.errors import ConflictError
from standfast.store import Row


def write_private_file(
    path: str | Path,
    content: str,
    *,
    overwrite: bool = False,
    exists_code: str = "file_exists",
    prefix: str = ".standfast-",
) -> Row:
    """Write ``content`` to ``path`` atomically with ``0600`` permissions.

    Parent directories are created. Returns the path, byte size and
    SHA-256 of what was written. Refuses an existing target (checked
    again just before the rename, so a file created mid-write is not
    clobbered either) unless ``overwrite`` is explicit.
    """
    target = Path(path)
    if target.exists() and not overwrite:
        raise ConflictError(
            f"{target} already exists; pass overwrite to replace it", code=exists_code
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    data = content.encode("utf-8")
    fd, temporary = tempfile.mkstemp(dir=target.parent, prefix=prefix)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if target.exists() and not overwrite:
            raise ConflictError(
                f"{target} already exists; pass overwrite to replace it", code=exists_code
            )
        os.replace(temporary, target)
    except BaseException:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise
    os.chmod(target, 0o600)
    return {"path": str(target), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
