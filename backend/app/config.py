"""Settings from the environment. Defaults suit local development only."""
import math
import os
from pathlib import Path

APP_ENV = os.environ.get("APP_ENV", "development")
_LOCAL_DB = "postgresql+psycopg://arview:arview@localhost:5433/arview"
DATABASE_URL = os.environ.get("DATABASE_URL") or _LOCAL_DB
if APP_ENV == "production" and not os.environ.get("DATABASE_URL"):
    raise RuntimeError("DATABASE_URL must be set when APP_ENV=production")
# Signs session tokens. Required in production so a restart or a second worker does not sign everyone out.
AUTH_SECRET = os.environ.get("AUTH_SECRET", "")
if APP_ENV == "production" and len(AUTH_SECRET) < 32:
    raise RuntimeError("AUTH_SECRET must be set to at least 32 characters when APP_ENV=production")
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


def _optional_float(name: str, default: float, low: float, high: float = math.inf, *, low_strict: bool = False) -> float:
    """An empty value counts as unset. A value that is not a finite number in range only stops startup when
    Turnitin is switched on; with it off the default is used and nothing is sent anywhere."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    above_low = value > low if low_strict else value >= low
    if math.isfinite(value) and above_low and value <= high:
        return value
    if TURNITIN_ENABLED:
        bound = ("greater than" if low_strict else "at least") + f" {low:g}"
        raise RuntimeError(f"{name} must be a finite number {bound} and at most {high:g}, got {raw!r}")
    return default


TURNITIN_THRESHOLD = _optional_float("TURNITIN_THRESHOLD", 0.25, 0.0, 1.0)   # at or above this goes to the editor
TURNITIN_TIMEOUT_S = _optional_float("TURNITIN_TIMEOUT_S", 120.0, 0.0, low_strict=True)
TURNITIN_POLL_S = _optional_float("TURNITIN_POLL_S", 3.0, 0.0)
