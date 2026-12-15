"""
LangChain adapters (infrastructure) — the only place in rag-service that speaks HTTP.

These are the driven side of the hexagon: LangChain components that fulfil the pipeline's
`retrieve` / `generate` ports by calling the neighbouring microservices.

Why not the textbook LangChain setup:

* `KnowledgeServiceRetriever` calls knowledge-service over HTTP rather than embedding a
  FAISS/Chroma store in-process. An in-process store would delete a service from the
  request path — one fewer hop, one fewer node in the runtime call graph — and the
  dependency-complexity numbers this study reports (service hops, trace depth, AIS/ADS)
  are measurements OF that topology. LangChain orchestrates the architecture here; it does
  not replace it.

* `build_generate_port` posts to the LLM service's own `/v1/completions` instead of using
  a stock chat model. mock-llm's contract is custom on purpose: it carries `mode` and
  `query` so the deterministic extraction (first integer in the query -> orderId) happens
  server-side. That determinism is a methodology feature (invariant #3), and Class A'
  depends on it — swapping in a generic chat model would silently break the NL order lookup.
"""
import httpx
from langchain_core.callbacks import AsyncCallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from langchain_core.runnables import RunnableLambda
from pydantic import ConfigDict


class KnowledgeServiceRetriever(BaseRetriever):
    """LangChain retriever backed by the knowledge-service microservice."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    client: httpx.AsyncClient
    knowledge_url: str
    top_k: int = 4

    async def _aget_relevant_documents(
        self, query: str, *, run_manager: AsyncCallbackManagerForRetrieverRun | None = None
    ) -> list[Document]:
        r = await self.client.post(
            f"{self.knowledge_url}/search", json={"query": query, "top_k": self.top_k}
        )
        r.raise_for_status()
        return [
            Document(
                page_content=hit["text"],
                metadata={"id": hit["id"], "title": hit["title"], "score": hit["score"]},
            )
            for hit in r.json()["results"]
        ]

    def _get_relevant_documents(self, query: str, *, run_manager=None) -> list[Document]:
        raise NotImplementedError("rag-service is async-only; use ainvoke().")


def _to_hit(doc: Document) -> dict:
    """Document -> the pipeline's result dict. The pipeline stays LangChain-agnostic."""
    return {
        "id": doc.metadata["id"],
        "title": doc.metadata["title"],
        "score": doc.metadata["score"],
        "text": doc.page_content,
    }


def build_retrieve_port(client: httpx.AsyncClient, knowledge_url: str):
    """Fulfil the pipeline's `retrieve` port with the LangChain retriever above."""

    async def retrieve(query: str, top_k: int) -> list[dict]:
        retriever = KnowledgeServiceRetriever(
            client=client, knowledge_url=knowledge_url, top_k=top_k
        )
        docs = await retriever.ainvoke(query)
        return [_to_hit(d) for d in docs]

    return retrieve


def build_generate_port(client: httpx.AsyncClient, llm_url: str, max_tokens: int = 128):
    """Fulfil the pipeline's `generate` port with a LangChain Runnable over the LLM service.

    Returns the LLM's full envelope (answer + extracted + usage), not just text — the
    `extracted` field is what Class A' reads.
    """

    async def _call(payload: dict) -> dict:
        r = await client.post(
            f"{llm_url}/v1/completions",
            json={
                "prompt": payload["prompt"],
                "query": payload["query"],
                "mode": payload["mode"],
                "max_tokens": max_tokens,
            },
        )
        r.raise_for_status()
        return r.json()

    llm = RunnableLambda(_call).with_config(run_name="llm-completion")

    async def generate(prompt: str, query: str, mode: str) -> dict:
        return await llm.ainvoke({"prompt": prompt, "query": query, "mode": mode})

    return generate
