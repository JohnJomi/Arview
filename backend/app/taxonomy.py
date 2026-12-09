"""The subdomain list, kept as data (architecture.md §4) so faculty can change it without code."""
import json
import os
from pathlib import Path

# TAXONOMY_FILE lets tests (and a second journal) use another list without touching this one.
PATH = Path(os.environ.get("TAXONOMY_FILE") or Path(__file__).parent / "taxonomy.json")


def load(path: Path = PATH) -> dict:
    data = json.loads(path.read_text())
    names = data["subdomains"]
    if not names or len(set(names)) != len(names) or any(not n.strip() for n in names):
        raise ValueError(f"{path.name}: subdomains must be non-empty and unique")
    return data


def subdomains(path: Path = PATH) -> list[str]:
    return list(load(path)["subdomains"])
