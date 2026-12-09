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

# Turnitin Core API for the plagiarism stage (turnitin.py). Off by default: the manuscript PDF leaves our servers,
# so switch it on only after the licence and the authors' consent wording are settled. With it off the mock runs.
TURNITIN_ENABLED = os.environ.get("TURNITIN_ENABLED", "") == "1"
TURNITIN_URL = os.environ.get("TURNITIN_URL", "")                      # https://<tenant>.turnitin.com/api/v1
TURNITIN_API_KEY = os.environ.get("TURNITIN_API_KEY", "")              # from the licence; never commit it
TURNITIN_EULA_VERSION = os.environ.get("TURNITIN_EULA_VERSION", "")    # the EULA version Turnitin tells you to record
TURNITIN_INTEGRATION_NAME = os.environ.get("TURNITIN_INTEGRATION_NAME", "Arview")
TURNITIN_INTEGRATION_VERSION = os.environ.get("TURNITIN_INTEGRATION_VERSION", "1.0")


def _optional_float(name: str, default: float) -> float:
    """An empty value counts as unset. A malformed one only stops startup when Turnitin is switched on."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        if TURNITIN_ENABLED:
            raise RuntimeError(f"{name} must be a number, got {raw!r}") from None
        return default


TURNITIN_THRESHOLD = _optional_float("TURNITIN_THRESHOLD", 0.25)   # at or above this goes to the editor
TURNITIN_TIMEOUT_S = _optional_float("TURNITIN_TIMEOUT_S", 120.0)
TURNITIN_POLL_S = _optional_float("TURNITIN_POLL_S", 3.0)
