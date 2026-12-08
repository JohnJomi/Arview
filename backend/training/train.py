"""Train the subdomain classifier: python -m training.train FILE [options]   (run from backend/)

A person runs this offline (architecture.md §11). It never promotes the model: see training/promote.py.

Three models (LogReg, MLP, gradient boosting) each predict every subdomain on SPECTER2 embeddings. Papers are
split into train, calibration and test. Probabilities are Platt-calibrated on the calibration split; the
"models agree and are confident" threshold is chosen there too; everything reported is measured on the test
split, which no fitting step has seen.
"""
import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
from sklearn.base import clone
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, precision_recall_fscore_support
from sklearn.neural_network import MLPClassifier

from app import classifier, config, embeddings, taxonomy

from . import dataset, features

LABEL_THRESHOLD = 0.5
TARGET_PRECISION = 0.8   # share of "consensus" papers whose labels must be exactly right
MIN_CONSENSUS = 5        # a threshold must be backed by at least this many calibration papers


def prototypes(seed: int) -> dict:
    return {
        "logreg": LogisticRegression(C=1.0, max_iter=2000, class_weight="balanced"),
        "mlp": MLPClassifier(hidden_layer_sizes=(128,), alpha=1e-3, max_iter=500, random_state=seed),
        "boosting": HistGradientBoostingClassifier(max_iter=100, max_depth=3, learning_rate=0.1, random_state=seed),
    }


def split(rows: list[dict], seed: int, test_frac: float = 0.2, cal_frac: float = 0.25):
    """(train, calibration, test) row indexes and how the test set was chosen."""
    n = len(rows)
    n_test = max(1, round(n * test_frac))
    rng = np.random.RandomState(seed)
    if all(r["year"] is not None for r in rows):
        order = sorted(range(n), key=lambda i: (rows[i]["year"], i))
        test, rest, how = order[-n_test:], order[:-n_test], "newest papers by year"
    else:
        order = rng.permutation(n).tolist()
        test, rest, how = order[:n_test], order[n_test:], "random"
    rest = [rest[i] for i in rng.permutation(len(rest))]
    n_cal = max(1, round(len(rest) * cal_frac))
    return rest[n_cal:], rest[:n_cal], sorted(test), how


def fit(X_tr, Y_tr, X_cal, Y_cal, seed: int) -> dict:
    """One estimator per (model, subdomain), each with Platt coefficients fitted on the calibration split."""
    models, platt = {}, {}
    for name, proto in prototypes(seed).items():
        models[name], platt[name] = [], []
        for j in range(Y_tr.shape[1]):
            y = Y_tr[:, j]
            est = float(y[0]) if y.min() == y.max() else clone(proto).fit(X_tr, y)
            models[name].append(est)
            raw = np.full(len(X_cal), est) if isinstance(est, float) else est.predict_proba(X_cal)[:, 1]
            y_cal = Y_cal[:, j]
            if len(X_cal) and y_cal.min() != y_cal.max():
                lr = LogisticRegression(C=1.0).fit(classifier._logit(raw).reshape(-1, 1), y_cal)
                platt[name].append((float(lr.coef_[0][0]), float(lr.intercept_[0])))
            else:
                platt[name].append((1.0, 0.0))  # nothing to calibrate against
    return {"models": models, "platt": platt}


def probs(art: dict, X) -> dict:
    return {n: classifier.model_probs(art, n, X) for n in classifier.MODEL_NAMES}


def multi_hot(rows: list[dict], names: list[str]) -> np.ndarray:
    return np.array([[n in r["labels"] for n in names] for r in rows], dtype=int)


def ece(p: np.ndarray, y: np.ndarray, bins: int = 10) -> float:
    """Expected calibration error over every (paper, subdomain) probability."""
    p, y = p.ravel(), y.ravel()
    edges, total = np.linspace(0, 1, bins + 1), 0.0
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (p >= lo) & ((p < hi) if hi < 1 else (p <= hi))
        if m.any():
            total += m.mean() * abs(p[m].mean() - y[m].mean())
    return float(total)


def _hot(results: list[dict], width: int) -> np.ndarray:
    out = np.zeros((len(results), width), dtype=int)
    for i, r in enumerate(results):
        out[i, r["picked"]] = 1
    return out


def choose_consensus_threshold(results: list[dict], Y: np.ndarray, target: float) -> float:
    """Lowest confidence at which the agreeing papers' labels are exactly right at least `target` of the time."""
    hot = _hot(results, Y.shape[1])
    agreeing = [i for i, r in enumerate(results) if r["agree"]]
    for c in sorted({round(results[i]["confidence"], 4) for i in agreeing}):
        kept = [i for i in agreeing if results[i]["confidence"] >= c]
        if len(kept) >= MIN_CONSENSUS and (hot[kept] == Y[kept]).all(axis=1).mean() >= target:
            return float(c)
    return 1.01  # nothing qualifies: no paper counts as consensus


def evaluate(art: dict, X, Y: np.ndarray, majority: int) -> dict:
    """Scores on (X, Y). `majority` is the most common subdomain among the TRAINING papers, for the baseline."""
    per_model = probs(art, X)
    results = classifier.decide(per_model, art["label_threshold"], art["consensus_threshold"])
    hot, names = _hot(results, Y.shape[1]), art["labels"]
    p, r, f, support = precision_recall_fscore_support(Y, hot, zero_division=0)
    consensus = [i for i, res in enumerate(results) if res["consensus"]]
    baseline = np.zeros_like(Y)
    baseline[:, majority] = 1
    return {
        "papers": int(len(Y)),
        "per_subdomain": {n: {"precision": round(float(p[j]), 3), "recall": round(float(r[j]), 3),
                              "f1": round(float(f[j]), 3), "papers": int(support[j])}
                          for j, n in enumerate(names)},
        "macro_f1": round(float(f1_score(Y, hot, average="macro", zero_division=0)), 3),
        "micro_f1": round(float(f1_score(Y, hot, average="micro", zero_division=0)), 3),
        "exact_match": round(float((hot == Y).all(axis=1).mean()), 3),
        "calibration_error": round(ece(np.mean(list(per_model.values()), axis=0), Y), 3),
        "consensus": {
            "papers": len(consensus),
            "exact_match": round(float((hot[consensus] == Y[consensus]).all(axis=1).mean()), 3) if consensus else None,
        },
        "per_model_macro_f1": {
            n: round(float(f1_score(Y, _hot([{"picked": sorted(s)} for s in classifier.label_sets(
                per_model[n], art["label_threshold"])], Y.shape[1]), average="macro", zero_division=0)), 3)
            for n in classifier.MODEL_NAMES},
        "baseline_always_most_common": {
            "subdomain": names[majority],
            "macro_f1": round(float(f1_score(Y, baseline, average="macro", zero_division=0)), 3),
            "exact_match": round(float((baseline == Y).all(axis=1).mean()), 3)},
    }


def learning_curve(X, Y, tr, cal, te, names, seed: int) -> list[dict]:
    """Macro-F1 on the fixed test set when training on a fraction of the training papers."""
    rng, out = np.random.RandomState(seed), []
    order = [tr[i] for i in rng.permutation(len(tr))]
    for frac in (0.25, 0.5, 0.75, 1.0):
        part = order[:max(2, round(len(order) * frac))]
        art = {"labels": names, "label_threshold": LABEL_THRESHOLD, "consensus_threshold": 1.01,
               **fit(X[part], Y[part], X[cal], Y[cal], seed)}
        majority = int(np.argmax(Y[part].sum(axis=0)))
        out.append({"fraction": frac, "train_papers": len(part),
                    "macro_f1": evaluate(art, X[te], Y[te], majority)["macro_f1"]})
    return out


def data_hash(rows: list[dict]) -> str:
    canon = json.dumps([[r["title"], r["abstract"], sorted(r["labels"])] for r in rows], sort_keys=True)
    return hashlib.sha256(canon.encode()).hexdigest()


def train(path: Path, out_dir: Path, seed: int, target: float, curve: bool, version: str | None,
          log=print) -> Path:
    names = taxonomy.subdomains()
    data = dataset.load(path, names)
    for p in data.problems:
        log(f"  line {p['line']}: {p['message']}")
    if "unknown_label" in data.problem_kinds():
        raise dataset.DatasetError("Some labels are not in the subdomain list; fix them first")
    errors, warnings = dataset.floor_report(data)
    if errors:
        raise dataset.DatasetError("Not enough examples: " + "; ".join(errors))
    for w in warnings:
        log(f"  warning: {w}")
    rows = data.rows
    if dataset.size_error(len(rows)):
        raise dataset.DatasetError(dataset.size_error(len(rows)))
    automatic = sorted({r["source"] for r in rows if r["source"].casefold() in ("openalex", "auto")})
    if automatic:
        log(f"  WARNING: labels from {', '.join(automatic)} are automatic. Use these numbers to check that the "
            "pipeline works, never to judge quality.")

    X, Y = features.embed_rows(rows), multi_hot(rows, names)
    tr, cal, te, how = split(rows, seed)
    log(f"  {len(tr)} to train, {len(cal)} to calibrate, {len(te)} to test (test = {how})")
    art = {"labels": names, "label_threshold": LABEL_THRESHOLD, "consensus_threshold": 1.01,
           **fit(X[tr], Y[tr], X[cal], Y[cal], seed)}
    cal_results = classifier.decide(probs(art, X[cal]), LABEL_THRESHOLD, 1.01)
    art["consensus_threshold"] = choose_consensus_threshold(cal_results, Y[cal], target)
    metrics = evaluate(art, X[te], Y[te], int(np.argmax(Y[tr].sum(axis=0))))

    version = version or datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    art.update({"version": version, "taxonomy_version": taxonomy.load()["version"],
                "embedding_model": embeddings.MODEL_VERSION, "trained_papers": len(tr),
                "created_at": datetime.now(timezone.utc).isoformat()})
    metrics.update({"version": version, "test_split": how, "data_sha256": data_hash(rows),
                    "papers_total": len(rows), "target_precision": target,
                    "consensus_threshold": art["consensus_threshold"], "label_threshold": LABEL_THRESHOLD,
                    "automatic_labels": automatic, "warnings": warnings})
    if curve:
        metrics["learning_curve"] = learning_curve(X, Y, tr, cal, te, names, seed)

    folder = out_dir / version
    if folder.exists():
        raise FileExistsError(f"{folder} already exists; versions are never overwritten")
    folder.mkdir(parents=True)
    joblib.dump(art, folder / classifier.MODEL_FILE)
    (folder / "metrics.json").write_text(json.dumps(metrics, indent=2))
    shutil.copy(taxonomy.PATH, folder / "taxonomy.json")
    return folder


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("file", type=Path, help="CSV or JSONL of labelled papers")
    ap.add_argument("--out-dir", type=Path, default=config.CLASSIFIER_DIR)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--target-precision", type=float, default=TARGET_PRECISION)
    ap.add_argument("--learning-curve", action="store_true", help="also report macro-F1 at 25-100%% of the data")
    ap.add_argument("--version", help="folder name; default is the UTC time")
    args = ap.parse_args(argv)
    try:
        folder = train(args.file, args.out_dir, args.seed, args.target_precision, args.learning_curve, args.version)
    except (dataset.DatasetError, embeddings.Unavailable) as exc:
        print(f"Stopped: {exc}")
        return 1
    m = json.loads((folder / "metrics.json").read_text())
    print(f"\nTrained {folder.name} on {m['papers_total']} papers. Test results:")
    print(f"  macro F1 {m['macro_f1']}   micro F1 {m['micro_f1']}   exact match {m['exact_match']}"
          f"   calibration error {m['calibration_error']}")
    base = m["baseline_always_most_common"]
    print(f"  baseline (always '{base['subdomain']}'): macro F1 {base['macro_f1']}, exact match {base['exact_match']}")
    for name, s in m["per_subdomain"].items():
        print(f"  {name:<28} precision {s['precision']:.2f}  recall {s['recall']:.2f}  f1 {s['f1']:.2f}  ({s['papers']} papers)")
    c = m["consensus"]
    print(f"  consensus on {c['papers']} test paper(s), exact match {c['exact_match']} "
          f"(threshold {m['consensus_threshold']}, target {m['target_precision']})")
    for point in m.get("learning_curve", []):
        print(f"  learning curve: {point['train_papers']:>4} papers -> macro F1 {point['macro_f1']}")
    print(f"\nNot live yet. After reviewing metrics.json, promote it: python -m training.promote {folder.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
