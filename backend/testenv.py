"""Import before anything from app: points tests at a throwaway database and folder."""
import atexit
import os
import shutil
import tempfile

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://arview:arview@localhost:5433/arview_test")
os.environ["APP_ENV"] = "test"
os.environ["TAXONOMY_FILE"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_taxonomy.json")
os.environ["STORAGE_DIR"] = tempfile.mkdtemp(prefix="arview-test-")
atexit.register(shutil.rmtree, os.environ["STORAGE_DIR"], ignore_errors=True)
