"""Check a labelled spreadsheet before training: python -m training.check_labels FILE

Prints problems row by row, how many examples each subdomain has, and, when a second expert labelled some
rows (columns subdomains2 / labeller2), how well the two experts agree. Agreement is the realistic ceiling
for the model's accuracy.
"""
import math
import sys
import warnings
from pathlib import Path

from sklearn.metrics import cohen_kappa_score

from . import dataset


def agreement(data: dataset.Dataset) -> list[tuple[str, int, float | None]]:
    """(subdomain, rows both experts labelled, Cohen's kappa or None if undefined)."""
    both = [r for r in data.rows if r["labels2"]]
    out = []
    for name in data.labels:
        a = [name in r["labels"] for r in both]
        b = [name in r["labels2"] for r in both]
        kappa = None
        if both:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # 0/0 when both experts gave the same answer on every paper
                value = cohen_kappa_score(a, b)
            kappa = None if math.isnan(value) else float(value)
        out.append((name, len(both), kappa))
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    try:
        data = dataset.load(Path(argv[0]))
    except dataset.DatasetError as exc:
        print(f"Cannot read the file: {exc}")
        return 1
    print(f"{len(data.rows)} usable row(s), {len(data.problems)} problem(s)\n")
    for p in data.problems:
        print(f"  line {p['line']}: {p['message']}")
    if data.problems:
        print()
    errors, warnings = dataset.floor_report(data)
    counts = data.counts()
    print("Examples per subdomain:")
    for name in data.labels:
        flag = "too few" if any(e.startswith(name + ":") for e in errors) else (
            "few" if any(w.startswith(name + ":") for w in warnings) else "ok")
        print(f"  {name:<28}{counts.get(name, 0):>5}   {flag}")
    rows2 = sum(1 for r in data.rows if r["labels2"])
    if rows2:
        print(f"\nExpert agreement on {rows2} paper(s) labelled twice (Cohen's kappa; 1 is perfect, 0 is chance):")
        for name, _, kappa in agreement(data):
            print(f"  {name:<28}{'n/a' if kappa is None else f'{kappa:.2f}':>5}")
    too_small = dataset.size_error(len(data.rows))
    if too_small:
        print(f"\n{too_small}")
    ready = not errors and not too_small and "unknown_label" not in data.problem_kinds()
    print("\nReady to train." if ready else "\nNot ready to train: fix the items above.")
    return 0 if ready else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
