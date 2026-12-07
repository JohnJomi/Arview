"""Build a PRACTICE dataset from OpenAlex: python -m training.make_practice_data [--per-topic N]

For trying the training pipeline with real papers before faculty labels exist. The labels are NOT expert
labels: they come from OpenAlex's automatic topics, mapped to our subdomains by hand below, and they are noisy
(a topic can be generic or mis-assigned). Numbers from this data show that the pipeline runs, not how good a
real model would be. Rows are marked source=openalex and training warns accordingly. The output is git-ignored.

No contact address is sent: the OpenAlex API works without one.
"""
import argparse
import csv
import http.client
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.openalex.org/works"
OUT = Path(__file__).parent / "data" / "practice-openalex.csv"

# Our subdomain -> OpenAlex topic ids (checked by name on 2026-12-07). Entrepreneurship has a single topic.
TOPICS = {
    "Organizational Behavior": ["T10006", "T13149", "T11696"],
    "Human Resource Management": ["T12843", "T12415", "T13812"],
    "Strategy": ["T13151", "T13137", "T13402"],
    "Entrepreneurship": ["T10058"],
    "International Business": ["T10415", "T14031", "T12428"],
}
MIN_WORDS = 40
MAX_PER_REQUEST = 100  # the API's page size; asking for more would silently return fewer


def abstract_text(inverted: dict) -> str:
    words = {}
    for word, positions in inverted.items():
        for p in positions:
            words[p] = word
    return " ".join(words[i] for i in sorted(words))


def fetch(topic: str, n: int, seed: int, cache: Path, tries: int = 4) -> list[dict]:
    """One topic's papers. Kept on disk, so a rerun after a dropped connection only fetches what is missing."""
    if n > MAX_PER_REQUEST:
        raise ValueError(f"A request returns at most {MAX_PER_REQUEST} papers, not {n}")
    saved = cache / f"{topic}-{n}-{seed}.json"
    if saved.is_file():
        return json.loads(saved.read_text())
    query = urllib.parse.urlencode({
        "filter": f"primary_topic.id:{topic},has_abstract:true,type:article",
        "sample": n, "seed": seed, "per-page": min(n, 100),
        "select": "id,title,publication_year,abstract_inverted_index"})
    for attempt in range(1, tries + 1):
        try:
            with urllib.request.urlopen(f"{API}?{query}", timeout=60) as res:
                results = json.load(res)["results"]
            break
        except (OSError, ValueError, http.client.HTTPException) as exc:  # network blips, truncated replies
            if attempt == tries:
                raise
            print(f"    {type(exc).__name__}; retrying ({attempt}/{tries - 1})", flush=True)
            time.sleep(3 * attempt)
    cache.mkdir(parents=True, exist_ok=True)
    saved.write_text(json.dumps(results))
    return results


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--per-topic", type=int, default=20, help="papers per topic (Entrepreneurship gets 3x)")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args(argv)
    if args.per_topic * 3 > MAX_PER_REQUEST:  # Entrepreneurship has one topic and asks for 3x
        ap.error(f"--per-topic can be at most {MAX_PER_REQUEST // 3}")
    rows, seen = [], set()
    for label, topics in TOPICS.items():
        each = args.per_topic * (3 // len(topics))
        for topic in topics:
            print(f"  {label}: {topic} ({each} papers; each request takes about 20 s)", flush=True)
            for work in fetch(topic, each, seed=1, cache=args.out.parent / ".openalex"):
                title, text = (work["title"] or "").strip(), abstract_text(work["abstract_inverted_index"] or {})
                if not title or len(text.split()) < MIN_WORDS or work["id"] in seen:
                    continue
                seen.add(work["id"])
                rows.append({"title": title, "abstract": text, "subdomains": label,
                             "year": work["publication_year"], "source": "openalex", "labeller": topic})
            time.sleep(0.3)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["title", "abstract", "subdomains", "year", "source", "labeller"])
        w.writeheader()
        w.writerows(rows)
    print(f"Wrote {len(rows)} practice papers to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
