"""
Knowledge service: document store + vector search.

Embeddings are a deliberately simple hashing bag-of-words model — the paper
benchmarks *architecture*, not retrieval quality, so the embedding function
is pluggable and kept dependency-free/deterministic. Swap in a real model
(e.g. sentence-transformers) behind the same /search contract if needed.
"""
import glob
import os

from fastapi import FastAPI
from pydantic import BaseModel

from embeddings import HashingBagOfWords
from store import VectorStore

app = FastAPI(title="knowledge-service")

DATA_DIR = os.getenv("KNOWLEDGE_DATA_DIR", "/data/knowledge")
STORE = VectorStore(HashingBagOfWords(dim=512))     # pluggable embedder


@app.on_event("startup")
def load_seed_docs():
    for path in sorted(glob.glob(os.path.join(DATA_DIR, "*.md"))):
        title = os.path.basename(path)
        with open(path, encoding="utf-8") as f:
            STORE.ingest(title, f.read())


class SearchRequest(BaseModel):
    query: str
    top_k: int = 4


class IngestRequest(BaseModel):
    title: str
    text: str


@app.post("/search")
def search(req: SearchRequest):
    return {"results": STORE.search(req.query, req.top_k)}


@app.post("/ingest")
def ingest(req: IngestRequest):
    added = STORE.ingest(req.title, req.text)
    return {"ingested_chunks": added, "total_chunks": len(STORE)}


@app.get("/health")
def health():
    return {"status": "ok", "chunks": len(STORE)}
