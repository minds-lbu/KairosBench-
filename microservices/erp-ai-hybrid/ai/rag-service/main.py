"""RAG service: retrieval (knowledge-service) + generation (mock-llm / real LLM).

Orchestration is a LangGraph StateGraph (pipeline.py); the LangChain components that
speak HTTP are in adapters.py. This module is only the HTTP edge: it wires the adapters
into the pipeline's ports and maps transport failures onto the 502 that llm-gateway's
circuit breaker and fail_open/fail_closed semantics are built around.
"""
import os

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from adapters import build_generate_port, build_retrieve_port
from escalation import AgentBudget, run_escalation
from pipeline import run_pipeline
from tool_adapters import ToolEndpoints, build_plan_port, build_tool_port

app = FastAPI(title="rag-service")

KNOWLEDGE_URL = os.getenv("KNOWLEDGE_URL", "http://localhost:8001")
LLM_URL = os.getenv("LLM_URL", "http://localhost:8003")
TOP_K = int(os.getenv("RAG_TOP_K", "4"))
TIMEOUT = httpx.Timeout(30.0, connect=2.0)

# C3 escalation agent (escalation.py). Tool hosts are inside the AI layer only.
TOOLS = ToolEndpoints(perception_url=os.getenv("PERCEPTION_URL", "http://localhost:8009"),
                      tools_url=os.getenv("TOOLS_URL", "http://localhost:8010"))
TOOL_TRANSPORT = os.getenv("TOOL_TRANSPORT", "mcp")          # direct | mcp — the A/B factor
BUDGET = AgentBudget(max_tool_calls=int(os.getenv("AGENT_MAX_TOOL_CALLS", "4")),
                     max_output_tokens=int(os.getenv("AGENT_MAX_OUTPUT_TOKENS", "512")))


class QueryRequest(BaseModel):
    query: str
    mode: str = "answer"      # "answer" | "extract" | "escalate" (C3 only)
    requestId: str | None = None
    # Present only on C3 escalations (llm-gateway's cascade). Ignored by the other modes,
    # so A'/B/C1 requests are handled exactly as before.
    request_class: str | None = None
    context: dict | None = None
    belief: dict | None = None


@app.post("/query")
async def query(req: QueryRequest):
    if req.mode == "escalate":
        return await escalate(req)
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        knowledge = build_retrieve_port(client, KNOWLEDGE_URL)
        llm = build_generate_port(client, LLM_URL)

        # Keep the two failures distinguishable: llm-gateway treats 502 as an AI-layer
        # fault, and B5 cares about which dependency actually broke.
        async def retrieve(q: str, top_k: int) -> list[dict]:
            try:
                return await knowledge(q, top_k)
            except httpx.HTTPError as e:
                raise HTTPException(status_code=502, detail=f"knowledge-service: {e}")

        async def generate(prompt: str, q: str, mode: str) -> dict:
            try:
                return await llm(prompt, q, mode)
            except httpx.HTTPError as e:
                raise HTTPException(status_code=502, detail=f"llm: {e}")

        # the SINGLE shared pipeline (see pipeline.py) — identical for the async worker
        return await run_pipeline(req.query, req.mode, req.requestId, retrieve, generate, TOP_K)


async def escalate(req: QueryRequest) -> dict:
    """C3: the bounded tool-using agent (second graph). An LLM transport failure is the
    same 502 as on the linear path, so llm-gateway's breaker and FailureMode apply."""
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        plan_port = build_plan_port(client, LLM_URL)

        async def plan(prompt, query, step, tools, default_action):
            try:
                return await plan_port(prompt, query, step, tools, default_action)
            except httpx.HTTPError as e:
                raise HTTPException(status_code=502, detail=f"llm: {e}")

        return await run_escalation(req.query, req.context or {}, req.belief or {}, req.requestId, plan,
                                    build_tool_port(client, TOOLS, TOOL_TRANSPORT), BUDGET, TOOL_TRANSPORT)


@app.get("/health")
async def health():
    return {"status": "ok"}
