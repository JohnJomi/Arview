"""Settings from the environment. Defaults suit local development only."""
import os
from pathlib import Path

APP_ENV = os.environ.get("APP_ENV", "development")
_LOCAL_DB = "postgresql+psycopg://arview:arview@localhost:5433/arview"
DATABASE_URL = os.environ.get("DATABASE_URL") or _LOCAL_DB
if APP_ENV == "production" and not os.environ.get("DATABASE_URL"):
    raise RuntimeError("DATABASE_URL must be set when APP_ENV=production")
STORAGE_DIR = Path(os.environ.get("STORAGE_DIR") or Path(__file__).resolve().parent.parent / "storage")

# Trained classifier: the folder holds one sub-folder per trained version and a CURRENT file naming the
# version a person has promoted. With no CURRENT file there is no model and the mock stage runs.
CLASSIFIER_DIR = Path(os.environ.get("CLASSIFIER_DIR") or Path(__file__).resolve().parent.parent / "models" / "classifier")
# Off: an editor reviews every paper's labels (architecture.md §7.4). Turn on only once the override rate is low.
CLASSIFIER_AUTO_ACCEPT = os.environ.get("CLASSIFIER_AUTO_ACCEPT", "") == "1"
