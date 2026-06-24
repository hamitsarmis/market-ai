"""Embedding backends for analog enrichment.

The default :class:`StubEmbedder` is deterministic and dependency-free so the
pipeline, tests, and the first backtest run offline with no API key or torch.
Real backends (bge-m3 local, Voyage hosted) plug into the same interface and are
lazy-imported so importing this module never requires their heavy deps.
"""

from __future__ import annotations

import hashlib
from typing import Protocol, runtime_checkable

import numpy as np


@runtime_checkable
class Embedder(Protocol):
    """Anything with a vector dimension and a text→vector method."""

    dim: int

    def embed(self, text: str) -> list[float]: ...

    def embed_batch(self, texts: list[str]) -> list[list[float]]: ...


class StubEmbedder:
    """Deterministic, dependency-free embedder.

    NOT semantic: identical text → identical unit vector (reproducible backtests),
    unrelated text → ~orthogonal vectors. Use it to exercise the pipeline; swap in
    bge-m3 / Voyage for retrieval that actually clusters similar events.
    """

    def __init__(self, dim: int = 1024) -> None:
        self.dim = dim

    def embed(self, text: str) -> list[float]:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        seed = int.from_bytes(digest[:8], "big")
        rng = np.random.default_rng(seed)
        vec = rng.standard_normal(self.dim)
        norm = float(np.linalg.norm(vec))
        if norm == 0.0:  # astronomically unlikely; keep it total
            vec[0] = 1.0
            norm = 1.0
        return (vec / norm).astype(float).tolist()

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [self.embed(t) for t in texts]


class BGEEmbedder:
    """Local bge-m3 via sentence-transformers (extra: ``intelligence[bge]``)."""

    def __init__(self, model: str = "BAAI/bge-m3") -> None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:  # pragma: no cover - exercised only with extra
            raise ImportError(
                "BGEEmbedder needs sentence-transformers. Install intelligence[bge]."
            ) from exc
        self._model = SentenceTransformer(model)
        self.dim = int(self._model.get_sentence_embedding_dimension())

    def embed(self, text: str) -> list[float]:
        return self.embed_batch([text])[0]

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        vecs = self._model.encode(
            texts, normalize_embeddings=True, convert_to_numpy=True
        )
        return [v.astype(float).tolist() for v in vecs]


class VoyageEmbedder:
    """Hosted Voyage AI embeddings (extra: ``intelligence[voyage]``)."""

    def __init__(self, model: str = "voyage-3", dim: int = 1024) -> None:
        try:
            import voyageai
        except ImportError as exc:  # pragma: no cover - exercised only with extra
            raise ImportError(
                "VoyageEmbedder needs voyageai. Install intelligence[voyage]."
            ) from exc
        self._client = voyageai.Client()
        self._model = model
        self.dim = dim

    def embed(self, text: str) -> list[float]:
        return self.embed_batch([text])[0]

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        result = self._client.embed(texts, model=self._model)
        return [list(map(float, v)) for v in result.embeddings]


def get_embedder(name: str = "stub", *, dim: int = 1024, model: str | None = None) -> Embedder:
    """Factory. ``name`` ∈ {stub, bge, voyage}. Default is the offline stub."""
    key = name.lower()
    if key == "stub":
        return StubEmbedder(dim=dim)
    if key == "bge":
        return BGEEmbedder(model or "BAAI/bge-m3")
    if key == "voyage":
        return VoyageEmbedder(model or "voyage-3", dim=dim)
    raise ValueError(f"Unknown embedder '{name}'. Use one of: stub, bge, voyage.")
