"""Manuscript file storage.

The app only uses save/read/delete with a key, so an S3 class with the same three
methods can replace LocalStorage. Keys are built by the app, never from a file name.
"""
import os
import time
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
            try:
                f.write(data)
            except BaseException:
                # Only reached after "xb" created the file, so this never removes an existing one.
                f.close()
                path.unlink(missing_ok=True)
                raise

    def read(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        """Only for a file no committed row points at: a failed save, or an orphan sweep."""
        self._path(key).unlink(missing_ok=True)

    def keys_older_than(self, seconds: float) -> list[str]:
        """Keys of files last modified more than `seconds` ago."""
        cutoff = time.time() - seconds
        return sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*")
                      if p.is_file() and p.stat().st_mtime < cutoff)


files = LocalStorage(config.STORAGE_DIR)
