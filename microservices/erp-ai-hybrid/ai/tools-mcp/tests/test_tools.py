"""tools-mcp: the ACL over inventory/knowledge, and REST/MCP parity — no network."""
import asyncio
import json

import httpx
import pytest

pytest.importorskip("mcp")

from fastapi.testclient import TestClient  # noqa: E402
from mcp.client import Client  # noqa: E402

import main  # noqa: E402
from tools import ErpReadTools, KnowledgeTools, ToolHost  # noqa: E402

LEDGER = [{"seq": i, "type": "PICK", "quantity": -1} for i in range(30)]


def fake_upstream(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/stock/SKU-900":
        return httpx.Response(200, json={"sku": "SKU-900", "quantity": 12, "warehouse": "wh1", "internal": "x"})
    if path == "/stock/SKU-900/ledger":
        return httpx.Response(200, json=LEDGER)
    if path.startswith("/stock/"):
        return httpx.Response(404, json={})
    if path == "/search":
        k = json.loads(request.content)["top_k"]
        return httpx.Response(200, json={"results": [
            {"id": f"inventory-tolerance.md#{i}", "title": "inventory-tolerance.md", "score": 0.9 - i / 10,
             "text": "A divergence open for less than 10 seconds is inside the gate-scan window."}
            for i in range(k)]})
    return httpx.Response(500)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    http = httpx.Client(transport=httpx.MockTransport(fake_upstream))
    host = ToolHost(ErpReadTools(http, "http://inv"), KnowledgeTools(http, "http://kn"))
    monkeypatch.setattr(main, "host", host)
    return host


def test_stock_is_cut_down_to_what_an_agent_needs(offline):
    assert offline.call("get_stock", {"sku": "SKU-900"}) == {"sku": "SKU-900", "quantity": 12, "warehouse": "wh1"}


def test_ledger_is_size_bounded_so_it_cannot_flood_a_context(offline):
    r = offline.call("get_ledger", {"sku": "SKU-900", "limit": 500})
    assert len(r["movements"]) == 20 and r["total"] == 30
    assert r["movements"][-1]["seq"] == 29


def test_unknown_skus_and_tools_are_reported_not_raised(offline):
    assert "error" in offline.call("get_stock", {"sku": "SKU-404"})
    assert "error" in offline.call("drop_table", {})
    assert "error" in offline.call("get_stock", {"nope": 1})


def test_policy_search_returns_bounded_hits(offline):
    r = offline.call("search_policy", {"query": "gate scan window", "k": 50})
    assert len(r["results"]) == 8


def test_there_is_no_write_tool_anywhere(offline):
    async def names():
        async with Client(main.erp_mcp) as c:
            erp = {t.name for t in (await c.list_tools()).tools}
        async with Client(main.knowledge_mcp) as c:
            kn = {t.name for t in (await c.list_tools()).tools}
        return erp, kn
    erp, kn = asyncio.run(names())
    assert erp == {"get_stock", "get_ledger"} and kn == {"search_policy"}


def test_rest_and_mcp_return_the_same_result(offline):
    async def via_mcp():
        async with Client(main.erp_mcp) as c:
            r = await c.call_tool("get_stock", {"sku": "SKU-900"})
            return json.loads(r.content[0].text)
    with TestClient(main.app) as client:
        rest = client.post("/v1/tools/get_stock", json={"sku": "SKU-900"}).json()
        streamable = client.post("/erp/mcp", headers={"Accept": "application/json, text/event-stream"},
                                 json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                       "params": {"name": "get_stock", "arguments": {"sku": "SKU-900"}}})
        assert streamable.status_code == 200, streamable.text
        over_http = json.loads(streamable.json()["result"]["content"][0]["text"])
    assert rest == asyncio.run(via_mcp()) == over_http
