"""Load labelled papers from a faculty spreadsheet (CSV) or an editor export (JSONL).

Columns: title, abstract, subdomains (required); year, source, labeller, subdomains2, labeller2, notes (optional).
`subdomains` may hold several names separated by ; | or ,. Bad rows are dropped and reported, never guessed at.
"""
import csv
import io
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from app import taxonomy

MIN_PER_LABEL = 10   # below this a subdomain cannot be learned: training refuses
WARN_PER_LABEL = 30  # below this results are unstable: training warns
MIN_TEST = 5         # papers held out to test on (20% of the data)
REQUIRED = ("title", "abstract", "subdomains")


class DatasetError(ValueError):
    pass


@dataclass
class Dataset:
    rows: list[dict] = field(default_factory=list)
    problems: list[dict] = field(default_factory=list)  # {line, kind, message}
    labels: list[str] = field(default_factory=list)     # the taxonomy the rows were checked against

    def counts(self) -> Counter:
        return Counter(label for r in self.rows for label in r["labels"])

    def problem_kinds(self) -> set[str]:
        return {p["kind"] for p in self.problems}


def split_labels(value) -> list[str]:
    parts = value if isinstance(value, list) else re.split(r"[;|,]", str(value or ""))
    return [p.strip() for p in parts if str(p).strip()]


def _read(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    # The header's most common separator: `,`, or `;` as some spreadsheet locales write it. Quotes are always ".
    # (csv.Sniffer is not used: it guesses the quote character from the header alone and can mangle rows.)
    delimiter = max(",;\t", key=text.split("\n", 1)[0].count)
    # Not splitlines(): an abstract may hold line breaks inside its quotes (common in spreadsheets).
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)
    missing = [c for c in REQUIRED if c not in (reader.fieldnames or [])]
    if missing:
        raise DatasetError(f"{path.name}: missing column(s): {', '.join(missing)}")
    return list(reader)


def _canonical(labels: list[str], names: list[str]) -> tuple[list[str], list[str]]:
    """Match names to the taxonomy ignoring case and spacing. Returns (known, unknown)."""
    by_key = {re.sub(r"\s+", " ", n).casefold(): n for n in names}
    known, unknown = [], []
    for label in labels:
        match = by_key.get(re.sub(r"\s+", " ", label).casefold())
        if match is None:
            unknown.append(label)
        elif match not in known:
            known.append(match)
    return known, unknown


def load(path: Path, names: list[str] | None = None) -> Dataset:
    path = Path(path)
    names = names or taxonomy.subdomains()
    data = Dataset(labels=list(names))
    seen: set[str] = set()
    for line, raw in enumerate(_read(path), start=2):  # line 1 is the header
        def problem(kind: str, message: str) -> None:
            data.problems.append({"line": line, "kind": kind, "message": message})

        title = " ".join(str(raw.get("title") or "").split())
        abstract = " ".join(str(raw.get("abstract") or "").split())
        if not title or not abstract:
            problem("blank", "title or abstract is empty")
            continue
        known, unknown = _canonical(split_labels(raw.get("subdomains")), names)
        if unknown:
            problem("unknown_label", f"not in the subdomain list: {', '.join(unknown)}")
            continue
        if not known:
            problem("no_label", "no subdomain given")
            continue
        key = re.sub(r"\W+", " ", title).casefold().strip()
        if key in seen:
            problem("duplicate", f"same title as an earlier row: {title[:60]}")
            continue
        seen.add(key)
        second, bad2 = _canonical(split_labels(raw.get("subdomains2")), names)
        if bad2:
            problem("unknown_label", f"second labeller, not in the subdomain list: {', '.join(bad2)}")
        year = str(raw.get("year") or "").strip()
        data.rows.append({
            "title": title, "abstract": abstract, "labels": known, "labels2": second,
            "year": int(year) if year.isdigit() else None,
            "source": str(raw.get("source") or "").strip(),
        })
    return data


def size_error(n: int) -> str | None:
    """Why `n` papers cannot be split into train, calibration and a test set of MIN_TEST, if they cannot."""
    if n * 0.2 < MIN_TEST:
        return f"{n} papers is too few to hold out a test set of {MIN_TEST}; at least {MIN_TEST * 5} are needed"
    return None


def floor_report(data: Dataset) -> tuple[list[str], list[str]]:
    """(errors, warnings) about how many examples each subdomain has."""
    counts, errors, warnings = data.counts(), [], []
    for name in data.labels:
        n = counts.get(name, 0)
        if n < MIN_PER_LABEL:
            errors.append(f"{name}: {n} example(s); at least {MIN_PER_LABEL} are needed to learn it")
        elif n < WARN_PER_LABEL:
            warnings.append(f"{name}: {n} example(s); under {WARN_PER_LABEL} the results are unstable")
    return errors, warnings
