"""Run: python -m unittest test_storage (from backend/)."""
import io
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import testenv  # noqa: F401  (must come before app)
from app.storage import LocalStorage


class Storage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = LocalStorage(Path(tmp.name))

    def test_saves_and_never_overwrites(self):
        self.store.save("s1/v1.pdf", b"first")
        with self.assertRaises(FileExistsError):
            self.store.save("s1/v1.pdf", b"second")
        self.assertEqual(self.store.read("s1/v1.pdf"), b"first")
        self.store.delete("s1/v1.pdf")
        self.store.delete("s1/v1.pdf")

    def test_a_failed_write_leaves_no_partial_file(self):
        class DiskFull(io.FileIO):
            def write(self, data):
                super().write(data[:2])  # part of the file reaches the disk
                raise OSError(28, "No space left on device")

        with mock.patch("app.storage.open", create=True,
                        side_effect=lambda path, mode, opener: DiskFull(path, mode, opener=opener)):
            with self.assertRaises(OSError):
                self.store.save("s1/v1.pdf", b"data")
        self.assertFalse((self.store.root / "s1/v1.pdf").exists())
        self.store.save("s1/v1.pdf", b"retry")  # the key is free again
        self.assertEqual(self.store.read("s1/v1.pdf"), b"retry")

    def test_lists_only_files_past_the_grace_period(self):
        self.store.save("s1/v1.pdf", b"old")
        self.store.save("s2/v1.pdf", b"new")
        old = time.time() - 7200
        os.utime(self.store.root / "s1/v1.pdf", (old, old))
        self.assertEqual(self.store.keys_older_than(3600), ["s1/v1.pdf"])

    def test_keys_cannot_leave_the_folder(self):
        for key in ("../x.pdf", "/etc/hosts", "s1/../../x", ""):
            with self.assertRaises(ValueError, msg=key):
                self.store.save(key, b"x")


if __name__ == "__main__":
    unittest.main()
