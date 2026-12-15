"""
The RAG pipeline (domain orchestration), as a LangGraph StateGraph.

    retrieve ──▶ generate ──▶ END

This is the SINGLE shared pipeline used by BOTH the synchronous rag-service and the
event-driven rag-worker — the worker drives this very same POST /query, so Benchmark 6
still varies only the communication pattern, never the pipeline (invariant #4).

Two deliberate choices, so the framework does not quietly change the system under study:

* The graph is LINEAR. A self-correcting / re-retrieving graph would give variable hop
  counts and a heavy-tailed latency distribution, invalidating every B1/B4/B6 number
  already collected. Grow it only together with a re-baseline.

* Retrieval and generation stay injected PORTS (async callables), handed to the graph
  per invocation via `configurable`. The LangChain adapters that actually speak HTTP live
  in adapters.py. That keeps this module framework-light and testable with fakes and —
  crucially — keeps knowledge-service and the LLM as real network hops instead of
  collapsing them into an in-process vector store.

The graph is compiled ONCE at import: compilation is not free, and doing it per request
would add latency to every measured AI call.
"""
from typing import Awaitable, Callable, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from opentelemetry import trace

tracer = trace.get_tracer("rag-service")

# ports: retrieve(query, top_k) -> results;  generate(prompt, query, mode) -> gen
Retrieve = Callable[[str, int], Awaitable[list[dict]]]
Generate = Callable[[str, str, str], Awaitable[dict]]


class RagState(TypedDict, total=False):
    query: str
    mode: str
    request_id: str | None
    top_k: int
    results: list[dict]
    prompt: str
    gen: dict
    response: dict


def build_prompt(query: str, mode: str, context_texts: list[str]) -> str:
    context = "\n---\n".join(context_texts)
    return f"Context:\n{context}\n\nMode: {mode}\nQuestion: {query}\nAnswer:"


def to_sources(results: list[dict]) -> list[dict]:
    return [{"id": r["id"], "title": r["title"], "score": r["score"]} for r in results]


def assemble_response(gen: dict, results: list[dict], request_id) -> dict:
    return {
        "answer": gen["answer"],
        "extracted": gen.get("extracted", {}),
        "sources": to_sources(results),
        "usage": gen.get("usage", {}),
        "degraded": False,
        "requestId": request_id,
    }


def request_class(mode: str) -> str:
    """`extract` is the Class A' path (NL order lookup); `answer` is Class B (assist)."""
    return "A'" if mode == "extract" else "B"


async def _retrieve_node(state: RagState, config: RunnableConfig) -> RagState:
    retrieve: Retrieve = config["configurable"]["retrieve"]
    # INTERNAL kind on purpose: docs/metrics.md counts CLIENT-kind spans as RPCs, and the
    # network hops are already captured by the httpx spans. Keeping these node spans
    # INTERNAL adds per-stage timing without inflating the RPC-count or service-hop
    # metrics. It does add ~2 spans and one level of depth per AI request — recorded in
    # docs/metrics.md, because raw span/depth counts stop being comparable with old runs.
    with tracer.start_as_current_span("rag.retrieve", kind=trace.SpanKind.INTERNAL) as span:
        span.set_attribute("request_class", request_class(state["mode"]))
        span.set_attribute("rag.mode", state["mode"])
        span.set_attribute("rag.top_k", state["top_k"])
        results = await retrieve(state["query"], state["top_k"])
        span.set_attribute("rag.retrieved_count", len(results))
    return {
        "results": results,
        "prompt": build_prompt(state["query"], state["mode"], [r["text"] for r in results]),
    }


async def _generate_node(state: RagState, config: RunnableConfig) -> RagState:
    generate: Generate = config["configurable"]["generate"]
    with tracer.start_as_current_span("rag.generate", kind=trace.SpanKind.INTERNAL) as span:
        span.set_attribute("request_class", request_class(state["mode"]))
        span.set_attribute("rag.mode", state["mode"])
        gen = await generate(state["prompt"], state["query"], state["mode"])
        usage = gen.get("usage") or {}
        if "output_tokens" in usage:
            span.set_attribute("llm.output_tokens", usage["output_tokens"])
    return {
        "gen": gen,
        "response": assemble_response(gen, state["results"], state.get("request_id")),
    }


def _build_graph():
    g = StateGraph(RagState)
    g.add_node("retrieve", _retrieve_node)
    g.add_node("generate", _generate_node)
    g.add_edge(START, "retrieve")
    g.add_edge("retrieve", "generate")
    g.add_edge("generate", END)
    return g.compile()


GRAPH = _build_graph()


async def run_pipeline(query: str, mode: str, request_id,
                       retrieve: Retrieve, generate: Generate, top_k: int = 4) -> dict:
    state = await GRAPH.ainvoke(
        {"query": query, "mode": mode, "request_id": request_id, "top_k": top_k},
        config={"configurable": {"retrieve": retrieve, "generate": generate}},
    )
    return state["response"]
