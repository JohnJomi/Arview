"""Local SPECTER2 embeddings (architecture.md §2.2: no external model API).

specter2_base plus the proximity adapter, CPU only, loaded once on first use.
Input is "title [SEP] abstract"; output rows are L2-normalised CLS vectors, so a
dot product is cosine similarity.
"""
import threading

import numpy as np

BASE, ADAPTER = "allenai/specter2_base", "allenai/specter2"
MODEL_VERSION = "specter2-proximity"
_lock = threading.Lock()
_model = _tok = None


class Unavailable(RuntimeError):
    pass


def load():
    global _model, _tok
    with _lock:
        if _model is None:
            try:
                from adapters import AutoAdapterModel
                from transformers import AutoTokenizer
                tok = AutoTokenizer.from_pretrained(BASE)
                model = AutoAdapterModel.from_pretrained(BASE)
                model.load_adapter(ADAPTER, source="hf", load_as="proximity", set_active=True)
                model.set_active_adapters("proximity")
                model.eval()
            except Exception as exc:
                raise Unavailable(f"SPECTER2 could not be loaded: {exc}") from exc
            _tok, _model = tok, model
    return _tok, _model


def embed(texts: list[str], batch: int = 8) -> np.ndarray:
    import torch
    tok, model = load()
    out = []
    with torch.no_grad():
        for i in range(0, len(texts), batch):
            enc = tok(texts[i:i + batch], padding=True, truncation=True, max_length=512,
                      return_tensors="pt", return_token_type_ids=False)
            out.append(model(**enc).last_hidden_state[:, 0, :].numpy())
    vecs = np.vstack(out).astype(np.float32)
    return vecs / np.linalg.norm(vecs, axis=1, keepdims=True)


def paper_text(title: str, abstract: str) -> str:
    sep = _tok.sep_token if _tok is not None else "[SEP]"
    return f"{title.strip()}{sep}{abstract.strip()}"
