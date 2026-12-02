"""Print each sample's SPECTER2 similarity to the AMJ profile, to pick SCOPE_THRESHOLD.

Run from backend/: python samples/calibrate_scope.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import scope  # noqa: E402

SAMPLES = Path(__file__).parent
for pdf in sorted(SAMPLES.glob("*.pdf")):
    lines = (pdf.with_suffix(".txt")).read_text().splitlines()
    title = lines[1] if len(lines) > 1 else pdf.stem
    body = scope.extract_text(pdf.read_bytes())
    opening = " ".join(body.split()[:400])
    fit = scope.topical_fit(title, "", opening)
    print(f"{fit['score']:.3f}  {pdf.stem}")
    for p, s in fit["passages"]:
        print(f"        {s:.3f}  {p[:80]}")
