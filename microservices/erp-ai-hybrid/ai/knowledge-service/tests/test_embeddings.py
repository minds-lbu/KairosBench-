import math

from embeddings import HashingBagOfWords, cosine


def test_embedding_is_l2_normalised():
    v = HashingBagOfWords(dim=128).embed("the return policy for opened electronics")
    assert math.isclose(math.sqrt(sum(x * x for x in v)), 1.0, rel_tol=1e-9)


def test_identical_text_has_cosine_one():
    e = HashingBagOfWords(dim=256)
    assert math.isclose(cosine(e.embed("stock reservations last 15 minutes"),
                               e.embed("stock reservations last 15 minutes")), 1.0, rel_tol=1e-9)


def test_related_text_scores_higher_than_unrelated():
    e = HashingBagOfWords(dim=512)
    q = e.embed("what is the return policy")
    related = cosine(q, e.embed("the return policy allows refunds"))
    unrelated = cosine(q, e.embed("inventory reservation ttl sweeper"))
    assert related > unrelated


def test_empty_text_embeds_without_error():
    v = HashingBagOfWords(dim=64).embed("")
    assert len(v) == 64 and sum(v) == 0.0
