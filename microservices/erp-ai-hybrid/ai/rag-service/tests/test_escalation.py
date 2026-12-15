"""The C3 escalation agent (second LangGraph graph) and its tool transports — no network."""
import asyncio
import json

import httpx
import pytest

pytest.importorskip("langgraph")

from escalation import TOOLS, AgentBudget, fill_args, run_escalation  # noqa: E402
from tool_adapters import ToolEndpoints, build_tool_port  # noqa: E402

CONTEXT = {"sku": "SKU-900", "believed_units": 12, "observed_units": 10.9, "persisted_ms": 2500}
BELIEF = {"action": "ADJUST", "confidence": 0.55, "reason": "low_confidence", "share": {"weight": 0.8}}
QUESTION = "Inventory discrepancy on SKU-900 ..."


def scripted_planner(script):
    """A fake LLM `plan` port that follows a script and honours the offered tool list."""
    seen = []

    async def plan(prompt, query, step, tools, default_action):
        seen.append({"prompt": prompt, "step": step, "tools": list(tools), "default_action": default_action})
        nxt = script[step] if step < len(script) else {"final": {"action": default_action, "rationale": "done"}}
        if "tool" in nxt and nxt["tool"] not in tools:
            nxt = {"final": {"action": default_action, "rationale": "out of tools"}}
        return {"answer": json.dumps(nxt), "usage": {"output_tokens": 10}}
    plan.seen = seen
    return plan


def recording_tools(results=None):
    calls = []

    async def call(name, args):
        calls.append((name, args))
        if results and name in results:
            return results[name]
        return {"ok": True, "tool": name}
    call.calls = calls
    return call


def run(plan, tools, budget=AgentBudget(max_tool_calls=4)):
    return asyncio.run(run_escalation(QUESTION, CONTEXT, BELIEF, "req-1", plan, tools, budget, transport="mcp"))


# ---------------------------------------------------------------- the loop

def test_the_agent_gathers_evidence_then_decides():
    plan = scripted_planner([{"tool": "explain", "args": {}}, {"tool": "search_policy", "args": {}},
                             {"final": {"action": "IGNORE", "rationale": "inside the scan window"}}])
    hits = {"search_policy": {"results": [{"id": "inventory-tolerance.md#2", "title": "inventory-tolerance.md",
                                           "score": 0.8, "text": "gate-scan window"}]}}
    tools = recording_tools(hits)
    r = run(plan, tools)
    assert r["answer"].startswith("IGNORE")
    assert r["action"] == "IGNORE" and r["degraded"] is False
    assert [c[0] for c in tools.calls] == ["explain", "search_policy"]
    assert r["agent"]["tool_calls"] == 2 and r["agent"]["llm_calls"] == 3
    assert r["agent"]["transport"] == "mcp"
    assert r["sources"] == [{"id": "inventory-tolerance.md#2", "title": "inventory-tolerance.md", "score": 0.8}]
    assert r["usage"]["output_tokens"] == 30


def test_missing_arguments_are_filled_from_the_decision_context():
    plan = scripted_planner([{"tool": "explain", "args": {}}, {"tool": "search_policy", "args": {"k": 2}}])
    tools = recording_tools()
    run(plan, tools)
    assert tools.calls[0] == ("explain", {"sku": "SKU-900", "believed_units": 12, "persisted_s": 2.5})
    assert tools.calls[1][1]["k"] == 2 and "query" in tools.calls[1][1]


def test_the_planner_sees_the_belief_and_every_tool_result():
    plan = scripted_planner([{"tool": "get_stock", "args": {}}])
    run(plan, recording_tools({"get_stock": {"sku": "SKU-900", "quantity": 12}}))
    assert plan.seen[0]["default_action"] == "ADJUST"
    assert '"quantity": 12' in plan.seen[1]["prompt"]
    assert "low_confidence" in plan.seen[0]["prompt"]


def test_the_tool_budget_is_enforced_by_offering_no_more_tools():
    plan = scripted_planner([{"tool": "history", "args": {}}] * 10)
    tools = recording_tools()
    r = run(plan, tools, AgentBudget(max_tool_calls=2))
    assert len(tools.calls) == 2
    assert plan.seen[-1]["tools"] == []
    assert r["action"] == "ADJUST"


def test_a_planner_that_ignores_the_budget_fails_the_escalation():
    async def stubborn(prompt, query, step, tools, default_action):
        return {"answer": json.dumps({"tool": "history", "args": {}}), "usage": {}}
    r = run(stubborn, recording_tools(), AgentBudget(max_tool_calls=1))
    assert r["degraded"] is True and r["reason"] == "unparseable_plan"


def test_unparseable_plans_degrade_rather_than_guess():
    async def rambling(prompt, query, step, tools, default_action):
        return {"answer": "I would probably adjust it", "usage": {}}
    r = run(rambling, recording_tools())
    assert r["degraded"] is True and r["answer"] == ""


def test_a_token_budget_forces_a_decision():
    plan = scripted_planner([{"tool": "history", "args": {}}] * 10)
    tools = recording_tools()
    r = run(plan, tools, AgentBudget(max_tool_calls=10, max_output_tokens=25))
    assert len(tools.calls) == 2   # 10 + 10 tokens used, the third call would exceed 25
    assert r["degraded"] is False


def test_a_failing_tool_is_evidence_not_a_crash():
    plan = scripted_planner([{"tool": "get_stock", "args": {}}])
    r = run(plan, recording_tools({"get_stock": {"error": "upstream failure"}}))
    assert r["agent"]["steps"][0]["error"] == "upstream failure"
    assert r["degraded"] is False


def test_fill_args_never_overrides_what_the_planner_chose():
    assert fill_args("get_stock", {"sku": "SKU-1"}, CONTEXT, QUESTION) == {"sku": "SKU-1"}
    assert set(TOOLS) == {"explain", "history", "request_modality", "search_policy", "get_stock", "get_ledger"}


# ---------------------------------------------------------------- transports

ENDPOINTS = ToolEndpoints(perception_url="http://perception:8009", tools_url="http://tools:8010")


def _port(transport, handler):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return build_tool_port(client, ENDPOINTS, transport)


def test_direct_transport_posts_to_the_rest_twin_on_the_owning_host():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json={"sku": "SKU-900"})
    out = asyncio.run(_port("direct", handler)("get_stock", {"sku": "SKU-900"}))
    assert out == {"sku": "SKU-900"}
    assert seen == ["http://tools:8010/v1/tools/get_stock"]


@pytest.mark.parametrize("tool,url", [("explain", "http://perception:8009/mcp"),
                                      ("get_ledger", "http://tools:8010/erp/mcp"),
                                      ("search_policy", "http://tools:8010/knowledge/mcp")])
def test_mcp_transport_speaks_json_rpc_tools_call_to_the_owning_server(tool, url):
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append((str(request.url), body["method"], body["params"]["name"], request.headers["accept"]))
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {
            "content": [{"type": "text", "text": json.dumps({"ok": tool})}], "isError": False}})
    out = asyncio.run(_port("mcp", handler)(tool, {"sku": "SKU-900"}))
    assert out == {"ok": tool}
    assert seen[0][:3] == (url, "tools/call", tool)
    assert "text/event-stream" in seen[0][3]


def test_mcp_tool_errors_and_protocol_errors_become_error_results():
    def tool_error(request):
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {
            "content": [{"type": "text", "text": "Error executing tool"}], "isError": True}})

    def rpc_error(request):
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "error": {"code": -32602, "message": "bad params"}})
    assert asyncio.run(_port("mcp", tool_error)("get_stock", {}))["error"] == "Error executing tool"
    assert asyncio.run(_port("mcp", rpc_error)("get_stock", {}))["error"] == "bad params"
