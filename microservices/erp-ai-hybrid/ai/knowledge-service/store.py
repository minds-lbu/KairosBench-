"""In-memory vector store (domain logic): holds chunks and ranks by cosine."""
from dataclasses import dataclass

from chunking import chunk
from embeddings import Embedder, cosine


@dataclass
class Document:
    id: str
    title: str
    text: str
    vector: list[float]


class VectorStore:
    """Holds embedded chunks and answers nearest-neighbour queries."""

    def __init__(self, embedder: Embedder):
        self._embedder = embedder
        self._docs: list[Document] = []

    def __len__(self) -> int:
        return len(self._docs)

    def ingest(self, title: str, text: str) -> int:
        """Chunk + embed ``text`` under ``title``; returns the number of chunks added."""
        added = 0
        for i, c in enumerate(chunk(text)):
            self._docs.append(Document(f"{title}#{i}", title, c, self._embedder.embed(c)))
            added += 1
        return added

    def search(self, query: str, top_k: int = 4) -> list[dict]:
        q = self._embedder.embed(query)
        ranked = sorted(self._docs, key=lambda d: cosine(q, d.vector), reverse=True)[:top_k]
        return [{"id": d.id, "title": d.title, "text": d.text,
                 "score": round(cosine(q, d.vector), 4)} for d in ranked]
