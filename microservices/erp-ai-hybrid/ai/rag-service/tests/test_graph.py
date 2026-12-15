"""
Tests for the LangGraph RAG pipeline.

These pin the properties the *research* depends on, not LangGraph's own behaviour:
the graph must keep the retrieve→generate ordering, must keep feeding retrieved
context into generation, and must preserve the Class A' extraction contract. The
ports stay injectable so this runs with fakes — no knowledge-service, no LLM.
"""
import asyncio

import pytest

from pipeline import GRAPH, request_class, run_pipeline

RESULTS = [
    {"id": "returns.md#0", "title": "returns.md", "text": "Refunds within 30 days.", "score": 0.9},
    {"id": "shipping.md#0", "title": "shipping.md", "text": "Ships in 3-5 days.", "score": 0.4},
]


def _fakes(gen_result, log):
    async def retrieve(query, top_k):
        log.append(("retrieve", query, top_k))
        return RESULTS

    async def generate(prompt, query, mode):
        log.append(("generate", prompt, mode))
        return gen_result

    return retrieve, generate


def test_graph_runs_retrieve_then_generate():
    log = []
    retrieve, generate = _fakes({"answer": "yes", "usage": {}}, log)
    asyncio.run(run_pipeline("can I return this?", "answer", "req-1", retrieve, generate, top_k=4))
    assert [step[0] for step in log] == ["retrieve", "generate"]


def test_retrieved_context_reaches_the_generate_node():
    log = []
    retrieve, generate = _fakes({"answer": "yes", "usage": {}}, log)
    asyncio.run(run_pipeline("return policy?", "answer", "req-2", retrieve, generate, top_k=4))
    prompt = next(step[1] for step in log if step[0] == "generate")
    assert "Refunds within 30 days." in prompt
    assert "Ships in 3-5 days." in prompt


def test_top_k_is_passed_through_to_retrieval():
    log = []
    retrieve, generate = _fakes({"answer": "yes", "usage": {}}, log)
    asyncio.run(run_pipeline("q", "answer", "req-3", retrieve, generate, top_k=7))
    assert log[0] == ("retrieve", "q", 7)


def test_extract_mode_survives_the_graph_and_returns_extracted():
    """Class A' guard: mode='extract' must reach the LLM and `extracted` must survive.

    order-service's /orders/nl-lookup depends on this — mock-llm pulls the order id
    out of the query and returns it under `extracted`. If the graph ever drops the
    mode or the extracted field, A' silently starts answering about the wrong order.
    """
    log = []
    gen = {"answer": "", "extracted": {"orderId": "1"}, "usage": {}}
    retrieve, generate = _fakes(gen, log)
    out = asyncio.run(run_pipeline("status of order 1?", "extract", "req-4", retrieve, generate))
    assert next(step[2] for step in log if step[0] == "generate") == "extract"
    assert out["extracted"] == {"orderId": "1"}


def test_response_envelope_is_unchanged():
    """llm-gateway and rag-worker parse this shape; it is a wire contract."""
    log = []
    gen = {"answer": "yes", "extracted": {}, "usage": {"output_tokens": 12}}
    retrieve, generate = _fakes(gen, log)
    out = asyncio.run(run_pipeline("q", "answer", "req-5", retrieve, generate))
    assert set(out) == {"answer", "extracted", "sources", "usage", "degraded", "requestId"}
    assert out["degraded"] is False
    assert out["requestId"] == "req-5"
    assert out["sources"] == [
        {"id": "returns.md#0", "title": "returns.md", "score": 0.9},
        {"id": "shipping.md#0", "title": "shipping.md", "score": 0.4},
    ]


def test_graph_is_compiled_once_at_import():
    """Compiling per request would add latency to every measured AI call."""
    from pipeline import GRAPH as again
    assert again is GRAPH


@pytest.mark.parametrize("mode,expected", [("extract", "A'"), ("answer", "B")])
def test_request_class_is_derived_from_mode(mode, expected):
    """Span tagging: extract == the A' NL-lookup path, answer == the B assist path."""
    assert request_class(mode) == expected
