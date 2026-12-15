"""
Pluggable embedding model (domain logic).

The paper benchmarks *architecture*, not retrieval quality, so the default
embedder is a deliberately simple, dependency-free hashing bag-of-words. It is
hidden behind the ``Embedder`` protocol so a real model (e.g.
sentence-transformers) can be swapped in behind the same contract without
touching the store or the API.
"""
import math
from typing import Protocol


class Embedder(Protocol):
    dim: int
    def embed(self, text: str) -> list[float]: ...


class HashingBagOfWords:
    """Dependency-free BoW embedding: token -> hash bucket, L2-normalised."""

    def __init__(self, dim: int = 512):
        self.dim = dim

    def embed(self, text: str) -> list[float]:
        import re
        vec = [0.0] * self.dim
        for token in re.findall(r"[a-z0-9]+", text.lower()):
            vec[hash(token) % self.dim] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]


def cosine(a: list[float], b: list[float]) -> float:
    """Cosine similarity of two L2-normalised vectors (dot product)."""
    return sum(x * y for x, y in zip(a, b))
