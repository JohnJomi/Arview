"""Manuscript file storage.

The app only uses save/read/delete with a key, so an S3 class with the same three
methods can replace LocalStorage. Keys are built by the app, never from a file name.
"""
import os
from pathlib import Path

from . import config


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root.resolve()

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root) or path == self.root:
            raise ValueError(f"Invalid storage key: {key!r}")
        return path

    def save(self, key: str, data: bytes) -> None:
        """Write a new file; an existing key is never overwritten."""
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(path, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
            f.write(data)

    def read(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        """Only for undoing a save whose database transaction failed."""
        self._path(key).unlink(missing_ok=True)


files = LocalStorage(config.STORAGE_DIR)
