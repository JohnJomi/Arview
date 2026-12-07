"""SPECTER2 embeddings of labelled papers, cached so repeat runs are fast.

The cache is keyed on the text and the embedding model version, so a new model never reuses old vectors.
"""
import hashlib
from pathlib import Path

import numpy as np

from app import embeddings

CACHE = Path(__file__).parent / "data" / ".cache"


def _key(text: str) -> str:
    return hashlib.sha256(f"{embeddings.MODEL_VERSION}\n{text}".encode()).hexdigest()


def embed_rows(rows: list[dict], cache: Path | None = None) -> np.ndarray:
    cache = cache or CACHE
    texts = [embeddings.paper_text(r["title"], r["abstract"]) for r in rows]
    keys = [_key(t) for t in texts]
    cache.mkdir(parents=True, exist_ok=True)
    vecs: list = [None] * len(rows)
    todo = []
    for i, key in enumerate(keys):
        path = cache / f"{key}.npy"
        if path.is_file():
            vecs[i] = np.load(path)
        else:
            todo.append(i)
    if todo:
        fresh = embeddings.embed([texts[i] for i in todo])
        for i, vec in zip(todo, fresh):
            np.save(cache / f"{keys[i]}.npy", vec)
            vecs[i] = vec
    return np.vstack(vecs).astype(np.float32)
