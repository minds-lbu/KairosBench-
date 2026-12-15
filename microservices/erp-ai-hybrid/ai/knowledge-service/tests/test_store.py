from embeddings import HashingBagOfWords
from store import VectorStore


def make_store():
    s = VectorStore(HashingBagOfWords(dim=512))
    s.ingest("returns.md", "Opened electronics may be returned within 30 days for a refund.")
    s.ingest("inventory.md", "Stock reservations are held for 15 minutes then auto-released.")
    return s


def test_ingest_counts_chunks():
    s = VectorStore(HashingBagOfWords(dim=128))
    added = s.ingest("doc.md", "one paragraph")
    assert added == 1
    assert len(s) == 1


def test_search_ranks_the_relevant_document_first():
    s = make_store()
    top = s.search("return policy for opened electronics", top_k=1)
    assert len(top) == 1
    assert top[0]["title"] == "returns.md"


def test_search_respects_top_k():
    s = make_store()
    assert len(s.search("anything", top_k=1)) == 1
