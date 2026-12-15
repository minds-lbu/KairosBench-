import asyncio

from pipeline import assemble_response, build_prompt, run_pipeline, to_sources

RESULTS = [
    {"id": "returns.md#0", "title": "returns.md", "text": "Refunds within 30 days.", "score": 0.9},
    {"id": "returns.md#1", "title": "returns.md", "text": "Opened electronics too.", "score": 0.7},
]
GEN = {"answer": "Yes, within 30 days.", "extracted": {"orderId": "1"}, "usage": {"output_tokens": 12}}


def test_build_prompt_includes_context_mode_and_question():
    prompt = build_prompt("can I return this?", "answer", ["A", "B"])
    assert "Context:\nA\n---\nB" in prompt
    assert "Mode: answer" in prompt
    assert "Question: can I return this?" in prompt


def test_to_sources_projects_id_title_score_only():
    assert to_sources(RESULTS) == [
        {"id": "returns.md#0", "title": "returns.md", "score": 0.9},
        {"id": "returns.md#1", "title": "returns.md", "score": 0.7},
    ]


def test_assemble_response_shape():
    r = assemble_response(GEN, RESULTS, "req-1")
    assert r["answer"] == "Yes, within 30 days."
    assert r["extracted"] == {"orderId": "1"}
    assert r["degraded"] is False
    assert r["requestId"] == "req-1"
    assert len(r["sources"]) == 2


def test_run_pipeline_feeds_retrieved_context_into_generation():
    seen = {}

    async def retrieve(q, top_k):
        seen["retrieve"] = (q, top_k)
        return RESULTS

    async def generate(prompt, q, mode):
        seen["prompt"] = prompt
        return GEN

    result = asyncio.run(run_pipeline("return policy?", "answer", "req-9", retrieve, generate, top_k=4))
    assert seen["retrieve"] == ("return policy?", 4)
    assert "Refunds within 30 days." in seen["prompt"]     # retrieved context reached generation
    assert result["requestId"] == "req-9"
    assert result["sources"][0]["title"] == "returns.md"
