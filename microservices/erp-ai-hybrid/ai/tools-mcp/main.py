"""
tools-mcp — erp-read-mcp and knowledge-mcp for the C3 escalation agent (runtime plane).

  /erp/mcp            erp-read-mcp   : get_stock, get_ledger
  /knowledge/mcp      knowledge-mcp  : search_policy
  POST /v1/tools/{n}  the same tools over plain REST (TOOL_TRANSPORT=direct)
  GET  /health

Called only from inside the AI layer (rag-service's escalation graph). Stateless
Streamable HTTP, so replicas scale behind a Service with no session affinity.

What this service must never become: a way for runtime agents to read the measurement
plane. There is no Prometheus/Tempo tool here — that lives in research/mcp only.
"""
from __future__ import annotations

import contextlib
import os

import httpx
from fastapi import FastAPI
from mcp.server.mcpserver import MCPServer

from tools import ErpReadTools, KnowledgeTools, ToolHost

INVENTORY_URL = os.getenv("INVENTORY_URL", "http://localhost:8084")
KNOWLEDGE_URL = os.getenv("KNOWLEDGE_URL", "http://localhost:8001")

http = httpx.Client(timeout=httpx.Timeout(float(os.getenv("TOOLS_TIMEOUT_S", "5")), connect=2.0))
erp = ErpReadTools(http, INVENTORY_URL)
knowledge = KnowledgeTools(http, KNOWLEDGE_URL)
host = ToolHost(erp, knowledge)

erp_mcp = MCPServer("erp-read", instructions=(
    "Read-only ERP stock data: current position and recent stock movements for a SKU. "
    "There is no write tool; decisions are returned to the caller, which posts them."))
knowledge_mcp = MCPServer("knowledge", instructions=(
    "Search the ERP policy corpus (inventory tolerance, cold chain, returns, shipping)."))


@erp_mcp.tool()
def get_stock(sku: str) -> dict:
    """Current stock position of a SKU as the ERP books it."""
    return host.call("get_stock", {"sku": sku})


@erp_mcp.tool()
def get_ledger(sku: str, limit: int = 10) -> dict:
    """The most recent stock movements of a SKU (newest last)."""
    return host.call("get_ledger", {"sku": sku, "limit": limit})


@knowledge_mcp.tool()
def search_policy(query: str, k: int = 3) -> dict:
    """Retrieve the policy passages most relevant to a question."""
    return host.call("search_policy", {"query": query, "k": k})


erp_app = erp_mcp.streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0")
knowledge_app = knowledge_mcp.streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0")


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
    async with contextlib.AsyncExitStack() as stack:
        await stack.enter_async_context(erp_mcp.session_manager.run())
        await stack.enter_async_context(knowledge_mcp.session_manager.run())
        yield


app = FastAPI(title="tools-mcp", lifespan=lifespan)


@app.post("/v1/tools/{name}")
def call_tool(name: str, args: dict) -> dict:
    return host.call(name, args)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "tools": sorted(host.fns)}


app.mount("/erp", erp_app)
app.mount("/knowledge", knowledge_app)
