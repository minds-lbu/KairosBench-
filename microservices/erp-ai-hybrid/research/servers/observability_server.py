"""
observability-mcp — read-only PromQL and TraceQL (research plane ONLY).

The measurement instrument, exposed to the *analyst* subagent. It must never be wired
into a runtime agent: the product plane and the measurement plane never merge (design
README §4). That is why it lives here, in research/, and nowhere under ai/.

Grafana also publishes an MCP server (mcp-grafana) that could replace this one; this
minimal version needs no Grafana API key and only reads.
"""
from __future__ import annotations

import os
import time

import httpx

from mcp.server.mcpserver import MCPServer

PROMETHEUS = os.getenv("PROMETHEUS_URL", "http://localhost:9090")
TEMPO = os.getenv("TEMPO_URL", "http://localhost:3200")


def _client() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(15.0, connect=3.0))


def promql(query: str, http: httpx.Client | None = None) -> dict:
    with (http or _client()) as c:
        r = c.get(f"{PROMETHEUS}/api/v1/query", params={"query": query})
        r.raise_for_status()
        data = r.json()["data"]
    return {"type": data["resultType"], "result": data["result"][:50]}


def promql_range(query: str, minutes: int = 15, step_s: int = 15, http: httpx.Client | None = None) -> dict:
    end = time.time()
    with (http or _client()) as c:
        r = c.get(f"{PROMETHEUS}/api/v1/query_range",
                  params={"query": query, "start": end - minutes * 60, "end": end, "step": step_s})
        r.raise_for_status()
        data = r.json()["data"]
    return {"type": data["resultType"], "series": len(data["result"]), "result": data["result"][:20]}


def traceql(query: str, limit: int = 20, http: httpx.Client | None = None) -> dict:
    with (http or _client()) as c:
        r = c.get(f"{TEMPO}/api/search", params={"q": query, "limit": max(1, min(limit, 100))})
        r.raise_for_status()
        traces = r.json().get("traces", [])
    return {"count": len(traces), "traces": [
        {"traceID": t.get("traceID"), "root": t.get("rootServiceName"), "name": t.get("rootTraceName"),
         "durationMs": t.get("durationMs")} for t in traces]}


def build() -> MCPServer:
    mcp = MCPServer("erp-observability", instructions=(
        "Read-only access to the measurement instrument: Prometheus (PromQL) and Tempo (TraceQL). "
        "For analysis of benchmark runs only. Request classes are tagged on spans as request_class."))

    @mcp.tool()
    def prom_query(query: str) -> dict:
        """Instant PromQL query, e.g. sum(rate(erp_llm_gateway_cascade_decisions_total[5m])) by (escalated)."""
        return promql(query)

    @mcp.tool()
    def prom_range(query: str, minutes: int = 15, step_s: int = 15) -> dict:
        """Range PromQL query over the last N minutes."""
        return promql_range(query, minutes, step_s)

    @mcp.tool()
    def trace_search(query: str, limit: int = 20) -> dict:
        """TraceQL search in Tempo, e.g. { span.request_class = "C3" && duration > 500ms }."""
        return traceql(query, limit)

    return mcp


if __name__ == "__main__":
    build().run()
