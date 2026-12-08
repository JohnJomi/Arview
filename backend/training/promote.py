"""Make a trained version live, or turn the model off: python -m training.promote VERSION | --clear

A person does this after reading the version's metrics.json (architecture.md §11: models are promoted
manually). It only writes the CURRENT file next to the versions; restart the API to load the change.
"""
import json
import os
import sys
from pathlib import Path

from app import classifier, config


def promote(version: str, directory: Path | None = None) -> dict:
    directory = directory or config.CLASSIFIER_DIR
    folder = (directory / version).resolve()
    if not folder.is_relative_to(directory.resolve()) or folder == directory.resolve():
        raise ValueError(f"Invalid version: {version!r}")
    if not (folder / classifier.MODEL_FILE).is_file() or not (folder / "metrics.json").is_file():
        raise FileNotFoundError(f"{folder} is not a trained version (needs {classifier.MODEL_FILE} and metrics.json)")
    try:  # before anything changes: a rejected promotion leaves the previous model live
        metrics = json.loads((folder / "metrics.json").read_text())
        metrics["macro_f1"], metrics["exact_match"], metrics["papers"]
    except (ValueError, KeyError) as exc:
        raise ValueError(f"{folder.name}/metrics.json is unreadable or incomplete: {exc}") from exc
    marker = directory / classifier.CURRENT_FILE
    tmp = marker.with_suffix(".tmp")
    tmp.write_text(version + "\n")
    os.replace(tmp, marker)  # all at once, so a reader never sees half a name
    classifier.reset()
    return metrics


def clear(directory: Path | None = None) -> bool:
    directory = directory or config.CLASSIFIER_DIR
    marker = directory / classifier.CURRENT_FILE
    existed = marker.is_file()
    marker.unlink(missing_ok=True)
    classifier.reset()
    return existed


def main(argv: list[str]) -> int:
    if argv == ["--clear"]:
        print("Model turned off; the mock stage runs." if clear() else "No model was live.")
        return 0
    if len(argv) != 1 or argv[0].startswith("-"):
        print(__doc__)
        return 2
    try:
        m = promote(argv[0])
    except (ValueError, FileNotFoundError) as exc:
        print(f"Not promoted: {exc}")
        return 1
    print(f"Promoted {argv[0]}: macro F1 {m['macro_f1']}, exact match {m['exact_match']} on {m['papers']} test papers.")
    if m.get("automatic_labels"):
        print(f"  Note: trained on automatic labels ({', '.join(m['automatic_labels'])}).")
    print("Restart the API to load it. Editors still review every paper's labels unless CLASSIFIER_AUTO_ACCEPT=1.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
