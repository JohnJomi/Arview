"""Run: python -m unittest test_storage (from backend/)."""
import tempfile
import unittest
from pathlib import Path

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

    def test_keys_cannot_leave_the_folder(self):
        for key in ("../x.pdf", "/etc/hosts", "s1/../../x", ""):
            with self.assertRaises(ValueError, msg=key):
                self.store.save(key, b"x")


if __name__ == "__main__":
    unittest.main()
