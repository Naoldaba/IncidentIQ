"""Embedding generation for the knowledge service (SRS §7.1, FR-21/22).

The prototype uses a **deterministic, local** embedding approach so the system
runs without a paid API (§8.1, AC-20). Text is hashed into a fixed-dimension
float vector that preserves token overlap — good enough for the demo's semantic
similarity while keeping the dependency footprint minimal.

When a real embedding provider is available (e.g. Gemini's embedding endpoint),
swap ``embed_text`` for the provider call; the ``EMBEDDING_DIMENSIONS`` constant
in ``models.knowledge`` must match the provider's output size.
"""

from __future__ import annotations

import hashlib
import math
from typing import Sequence

from app.models.knowledge import EMBEDDING_DIMENSIONS

# How many shingle tokens to combine for the hash-based embedding.
_SHINGLE_SIZE = 3


def _shingle(tokens: list[str], size: int) -> list[str]:
    if len(tokens) < size:
        return [" ".join(tokens)] if tokens else []
    return [" ".join(tokens[i : i + size]) for i in range(len(tokens) - size + 1)]


def embed_text(text: str) -> list[float]:
    """Produce a deterministic embedding vector for ``text``.

    Hash-based: each character-shingle hashes into a bucket in the output
    vector, accumulating counts, then the vector is L2-normalised. This gives
    a cosine-similarity signal proportional to token overlap — not as nuanced
    as a learned model, but free, local, and reproducible (§8.1).
    """
    dims = EMBEDDING_DIMENSIONS
    vec = [0.0] * dims
    tokens = text.lower().split()
    shingles = _shingle(tokens, _SHINGLE_SIZE)
    if not shingles:
        shingles = tokens or [text[:64]]
    for s in shingles:
        h = int(hashlib.sha256(s.encode("utf-8")).hexdigest(), 16)
        idx = h % dims
        vec[idx] += 1.0
        # Secondary bucket for spread.
        idx2 = (h >> 16) % dims
        vec[idx2] += 0.5

    # L2-normalise so cosine similarity = dot product.
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity between two vectors (already L2-normalised → dot product)."""
    if len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    return max(-1.0, min(1.0, dot))
