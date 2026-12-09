"""Subdomain classifier: loads a model a person trained and promoted, and predicts labels for a paper.

Training is offline and human-run (training/train.py, architecture.md §11); nothing here trains or promotes.
A model is a folder `<CLASSIFIER_DIR>/<version>/model.joblib` and is live only when `CLASSIFIER_DIR/CURRENT`
names it. The file is a plain dict (no custom classes), but joblib files can run code when loaded, so only
load models you trained yourself.

Features are SPECTER2 embeddings of "title [SEP] abstract" (embeddings.py). Each of three models predicts
every subdomain on its own (multi-label); each probability is then calibrated with Platt scaling (a, b below).
"""
import logging
import threading
from pathlib import Path
from typing import Optional

import numpy as np

from . import config, embeddings, taxonomy

MODEL_FILE = "model.joblib"
CURRENT_FILE = "CURRENT"
MODEL_NAMES = ("logreg", "mlp", "boosting")
EPS = 1e-6

log = logging.getLogger("uvicorn.error")
REQUIRED = {"version", "labels", "models", "platt", "label_threshold", "consensus_threshold"}
_lock = threading.Lock()
_loaded: dict = {}  # path -> artifact


class Unavailable(RuntimeError):
    """No promoted model, or it could not be used. The caller falls back to the mock stage."""


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, EPS, 1 - EPS)
    return np.log(p / (1 - p))


def calibrate(p: np.ndarray, a: float, b: float) -> np.ndarray:
    """Platt scaling: sigmoid(a * logit(p) + b). (1, 0) leaves p unchanged."""
    return 1.0 / (1.0 + np.exp(-(a * _logit(p) + b)))


def model_probs(art: dict, name: str, X: np.ndarray) -> np.ndarray:
    """Calibrated probability of every subdomain from one model: shape (rows, labels)."""
    cols = []
    for est, (a, b) in zip(art["models"][name], art["platt"][name]):
        # A subdomain with only one outcome in training is stored as the constant probability.
        raw = np.full(len(X), float(est)) if isinstance(est, float) else est.predict_proba(X)[:, 1]
        cols.append(calibrate(raw, a, b))
    return np.stack(cols, axis=1)


def label_sets(P: np.ndarray, threshold: float) -> list[frozenset]:
    """Subdomains with probability at or above the threshold; at least the most likely one."""
    out = []
    for row in P:
        picked = {j for j, p in enumerate(row) if p >= threshold} or {int(np.argmax(row))}
        out.append(frozenset(picked))
    return out


def decide(per_model: dict[str, np.ndarray], label_threshold: float, consensus_threshold: float) -> list[dict]:
    """Ensemble result for each row: the labels, how sure we are, and whether the models agree."""
    mean = np.mean([per_model[n] for n in MODEL_NAMES], axis=0)
    chosen = label_sets(mean, label_threshold)
    sets = {n: label_sets(per_model[n], label_threshold) for n in MODEL_NAMES}
    results = []
    for i, picked in enumerate(chosen):
        confidence = float(np.mean([mean[i, j] for j in picked]))
        agree = all(sets[n][i] == picked for n in MODEL_NAMES)
        results.append({"picked": sorted(picked), "confidence": confidence, "agree": agree,
                        "consensus": agree and confidence >= consensus_threshold})
    return results


def current_version(directory: Optional[Path] = None) -> Optional[str]:
    marker = (directory or config.CLASSIFIER_DIR) / CURRENT_FILE
    return marker.read_text().strip() if marker.is_file() else None


def load(directory: Optional[Path] = None) -> dict:
    """The promoted model. Raises Unavailable when there is none."""
    directory = directory or config.CLASSIFIER_DIR
    version = current_version(directory)
    if not version:
        raise Unavailable("No classifier has been promoted")
    path = (directory / version / MODEL_FILE).resolve()
    if not path.is_relative_to(directory.resolve()) or not path.is_file():
        raise Unavailable(f"Promoted classifier '{version}' has no {MODEL_FILE}")
    with _lock:
        if path not in _loaded:
            import joblib
            try:
                art = joblib.load(path)
                missing = REQUIRED - set(art) if isinstance(art, dict) else REQUIRED
                if missing or any(n not in art["models"] or n not in art["platt"] for n in MODEL_NAMES):
                    raise ValueError("the file is not a complete classifier")
            except Exception as exc:  # truncated file, wrong format, incompatible library version
                log.warning("Classifier '%s' could not be loaded, so the keyword stage runs: %s", version, exc)
                raise Unavailable(f"Promoted classifier '{version}' could not be loaded: {exc}") from exc
            _loaded.clear()  # one model at a time: promoting another replaces it
            _loaded[path] = art
    art = _loaded[path]
    # A model only answers in the subdomains it was trained on. If the list has changed since, its labels
    # would mean nothing to the editor or to reviewer matching, so it is not used.
    if list(art["labels"]) != taxonomy.subdomains():
        raise Unavailable(f"Promoted classifier '{version}' was trained on a different subdomain list")
    return art


def reset() -> None:
    """Forget the loaded model (after promoting another, and in tests)."""
    with _lock:
        _loaded.clear()


def predict(title: str, abstract: str, directory: Optional[Path] = None) -> dict:
    """Labels for one paper. Raises Unavailable when there is no model or SPECTER2 cannot run."""
    art = load(directory)  # first, so a missing model never loads SPECTER2
    try:
        X = embeddings.embed([embeddings.paper_text(title, abstract)])
    except embeddings.Unavailable as exc:
        raise Unavailable(str(exc)) from exc
    per_model = {n: model_probs(art, n, X) for n in MODEL_NAMES}
    result = decide(per_model, art["label_threshold"], art["consensus_threshold"])[0]
    names = art["labels"]
    mean = np.mean([per_model[n] for n in MODEL_NAMES], axis=0)[0]
    return {
        "version": art["version"],
        "labels": [names[j] for j in result["picked"]],
        "confidence": round(result["confidence"], 3),
        "consensus": result["consensus"],
        "scores": {names[j]: round(float(mean[j]), 3) for j in range(len(names))},
        "per_model": {n: [names[j] for j in sorted(label_sets(per_model[n], art["label_threshold"])[0])]
                      for n in MODEL_NAMES},
    }
