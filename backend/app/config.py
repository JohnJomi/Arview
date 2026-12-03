"""Settings from the environment. Defaults suit local development only."""
import os
from pathlib import Path

APP_ENV = os.environ.get("APP_ENV", "development")
_LOCAL_DB = "postgresql+psycopg://arview:arview@localhost:5433/arview"
DATABASE_URL = os.environ.get("DATABASE_URL") or _LOCAL_DB
if APP_ENV == "production" and not os.environ.get("DATABASE_URL"):
    raise RuntimeError("DATABASE_URL must be set when APP_ENV=production")
STORAGE_DIR = Path(os.environ.get("STORAGE_DIR") or Path(__file__).resolve().parent.parent / "storage")
