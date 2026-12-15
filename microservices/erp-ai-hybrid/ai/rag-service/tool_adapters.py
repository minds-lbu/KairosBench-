"""
Infrastructure for the C3 escalation agent: the planner port and the two tool transports.

TOOL_TRANSPORT=direct → POST {host}/v1/tools/<name>           (plain REST)
TOOL_TRANSPORT=mcp    → POST {host}/<server>/mcp  tools/call  (MCP, Streamable HTTP)

Both go to the SAME host and run the SAME tool implementation there (each tool host
serves a REST twin of its MCP tools), so the A/B contrast is the protocol alone.

The MCP client speaks the wire protocol directly — JSON-RPC ``tools/call`` against
stateless servers that answer in JSON — instead of importing the MCP SDK. Deliberate:
rag-service's dependencies are pinned exactly because it is under measurement, and the
SDK would drag an OpenTelemetry upgrade into the measured pipeline. Stateless servers
need no ``initialize`` handshake per request; a session-based client would amortise one
per session, so what is measured here is the per-call protocol cost.
"""
from __future__ import annotations

import itertools
import json
from dataclasses import dataclass

import httpx

PERCEPTION = {"explain", "history", "request_modality"}
ERP = {"get_stock", "get_ledger"}
KNOWLEDGE = {"search_policy"}


@dataclass(frozen=True)
class ToolEndpoints:
    perception_url: str
    tools_url: str

    def rest(self, name: str) -> str:
        base = self.perception_url if name in PERCEPTION else self.tools_url
        return f"{base.rstrip('/')}/v1/tools/{name}"

    def mcp(self, name: str) -> str:
        if name in PERCEPTION:
            return f"{self.perception_url.rstrip('/')}/mcp"
        server = "erp" if name in ERP else "knowledge"
        return f"{self.tools_url.rstrip('/')}/{server}/mcp"


def _unwrap(message: dict) -> dict:
    """JSON-RPC response → the tool's dict result, or {"error": ...}."""
    if "error" in message:
        return {"error": str(message["error"].get("message", "json-rpc error"))}
    result = message.get("result") or {}
    text = "".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
    if result.get("isError"):
        return {"error": text or "tool error"}
    try:
        out = json.loads(text)
    except json.JSONDecodeError:
        return {"text": text}
    return out if isinstance(out, dict) else {"value": out}


def build_tool_port(client: httpx.AsyncClient, endpoints: ToolEndpoints, transport: str):
    ids = itertools.count(1)

    async def direct(name: str, args: dict) -> dict:
        r = await client.post(endpoints.rest(name), json=args)
        r.raise_for_status()
        return r.json()

    async def mcp(name: str, args: dict) -> dict:
        body = {"jsonrpc": "2.0", "id": next(ids), "method": "tools/call",
                "params": {"name": name, "arguments": args}}
        r = await client.post(endpoints.mcp(name), json=body,
                              headers={"Accept": "application/json, text/event-stream"})
        r.raise_for_status()
        return _unwrap(r.json())

    return mcp if transport == "mcp" else direct


def build_plan_port(client: httpx.AsyncClient, llm_url: str, max_tokens: int = 128):
    """The LLM's `plan` mode (mock-llm: scripted; local-llm: real tool choice)."""

    async def plan(prompt: str, query: str, step: int, tools: list, default_action) -> dict:
        r = await client.post(f"{llm_url}/v1/completions", json={
            "prompt": prompt, "query": query, "mode": "plan", "max_tokens": max_tokens,
            "step": step, "tools": list(tools), "default_action": default_action})
        r.raise_for_status()
        return r.json()

    return plan
