"""
The C3 escalation agent — rag-service's SECOND graph (LangGraph), bounded tool use.

    plan ──(tool call)──▶ act ──▶ plan ──(final)──▶ finish ──▶ END
      └──────────────(final or failure)────────────▶ finish

Why a second graph and not a change to pipeline.py: the linear retrieve→generate graph
is what B1/B4/B6 measured, and growing it would break every collected number. This graph
serves only ``mode="escalate"`` (Class C3) and leaves the first byte-identical.

Bounded by design — the resource constraint applies to the LLM tier too:
  * at most ``max_tool_calls`` tool calls; after that no tools are OFFERED, so the
    planner must decide (a planner that calls an unoffered tool fails the escalation);
  * a soft output-token budget: tools stop being offered once the next planning step is
    predicted to exceed it;
  * an unparseable plan DEGRADES the result instead of guessing — a guessed action would
    become a real ERP write. llm-gateway's FailureMode then decides (fail_open keeps the
    small model's answer).

Retrieval is a tool here (``search_policy``), not a fixed first step: the agent reads the
policy only when it needs it, which is the agentic-RAG shape and its cost.

Ports, injected per invocation like pipeline.py:
  plan(prompt, query, step, tools, default_action) -> {"answer": <json>, "usage": {...}}
  call_tool(name, args) -> dict      (TOOL_TRANSPORT=direct|mcp, see tool_adapters.py)
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, TypedDict

import httpx
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from opentelemetry import trace

tracer = trace.get_tracer("rag-service")

ACTIONS = ("ADJUST", "FLAG_FOR_COUNT", "IGNORE")
TOOLS = ("explain", "history", "request_modality", "search_policy", "get_stock", "get_ledger")
RESULT_CHARS = 800

Plan = Callable[[str, str, int, list, Any], Awaitable[dict]]
CallTool = Callable[[str, dict], Awaitable[dict]]


@dataclass(frozen=True)
class AgentBudget:
    max_tool_calls: int = 4
    max_output_tokens: int | None = 512


class AgentState(TypedDict, total=False):
    query: str
    context: dict
    belief: dict
    request_id: Any
    transport: str
    steps: list
    llm_calls: int
    tokens: int
    last_tokens: int
    pending: dict | None
    decision: dict | None
    failure: str | None
    response: dict


def fill_args(tool: str, args: dict, context: dict, query: str) -> dict:
    """Arguments the planner left out, taken from the decision context. The planner's own
    choices always win."""
    sku = context.get("sku")
    defaults = {
        "explain": {"sku": sku, "believed_units": context.get("believed_units"),
                    "persisted_s": (context.get("persisted_ms") or 0) / 1000.0},
        "history": {"sku": sku, "n": 16},
        "request_modality": {"sku": sku, "modality": "tof", "seconds": 5},
        "search_policy": {"query": query[:300], "k": 3},
        "get_stock": {"sku": sku},
        "get_ledger": {"sku": sku, "limit": 10},
    }.get(tool, {})
    return {**defaults, **(args or {})}


def parse_plan(text: str, offered: list[str]) -> dict | None:
    m = re.search(r"\{.*\}", text or "", re.DOTALL)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    if isinstance(obj.get("final"), dict):
        action = str(obj["final"].get("action", "")).strip().upper()
        return {"final": {"action": action, "rationale": str(obj["final"].get("rationale", ""))}} \
            if action in ACTIONS else None
    if obj.get("tool") in offered:
        return {"tool": obj["tool"], "args": obj.get("args") if isinstance(obj.get("args"), dict) else {}}
    return None


def _can_offer_tools(state: AgentState, budget: AgentBudget) -> bool:
    if len(state["steps"]) >= budget.max_tool_calls:
        return False
    if budget.max_output_tokens is None:
        return True
    return state["tokens"] + state.get("last_tokens", 0) <= budget.max_output_tokens


def build_plan_prompt(state: AgentState, offered: list[str]) -> str:
    b = state["belief"] or {}
    lines = [
        f"Question: {state['query']}",
        f"The small sensor-fusion model proposes {b.get('action')} (confidence {b.get('confidence')}); "
        f"it escalated because: {b.get('reason')}.",
        f"Its view: {json.dumps(b, default=str)[:RESULT_CHARS]}",
        f"Decision context: {json.dumps(state['context'], default=str)[:RESULT_CHARS]}",
        "Evidence gathered so far:" if state["steps"] else "No evidence gathered yet.",
    ]
    for i, s in enumerate(state["steps"], 1):
        lines.append(f"  {i}. {s['tool']}({json.dumps(s['args'], default=str)}) -> "
                     f"{json.dumps(s['result'], default=str)[:RESULT_CHARS]}")
    lines.append(f"Tools you may call now: {', '.join(offered)}" if offered
                 else "You must decide now: no further tools are available.")
    return "\n".join(lines)


async def _plan_node(state: AgentState, config: RunnableConfig) -> AgentState:
    plan: Plan = config["configurable"]["plan"]
    budget: AgentBudget = config["configurable"]["budget"]
    offered = list(TOOLS) if _can_offer_tools(state, budget) else []
    with tracer.start_as_current_span("rag.agent.plan", kind=trace.SpanKind.INTERNAL) as span:
        span.set_attribute("request_class", "C3")
        span.set_attribute("rag.mode", "escalate")
        span.set_attribute("rag.agent.step", state["llm_calls"])
        span.set_attribute("rag.agent.tools_offered", len(offered))
        gen = await plan(build_plan_prompt(state, offered), state["query"], state["llm_calls"], offered,
                         (state["belief"] or {}).get("action"))
        tokens = int((gen.get("usage") or {}).get("output_tokens", 0) or 0)
        span.set_attribute("llm.output_tokens", tokens)
    parsed = parse_plan(gen.get("answer", ""), offered)
    update: AgentState = {"llm_calls": state["llm_calls"] + 1, "tokens": state["tokens"] + tokens,
                          "last_tokens": tokens, "pending": None}
    if parsed is None:
        update["failure"] = "unparseable_plan"
    elif "final" in parsed:
        update["decision"] = parsed["final"]
    else:
        update["pending"] = parsed
    return update


async def _act_node(state: AgentState, config: RunnableConfig) -> AgentState:
    call: CallTool = config["configurable"]["call_tool"]
    name = state["pending"]["tool"]
    args = fill_args(name, state["pending"]["args"], state["context"], state["query"])
    started = time.perf_counter()
    with tracer.start_as_current_span("rag.agent.tool", kind=trace.SpanKind.INTERNAL) as span:
        span.set_attribute("request_class", "C3")
        span.set_attribute("gen_ai.tool.name", name)
        span.set_attribute("rag.tool_transport", state["transport"])
        try:
            result = await call(name, args)
        except (httpx.HTTPError, ValueError) as e:
            result = {"error": f"transport: {e.__class__.__name__}"}
    step = {"tool": name, "args": args, "ms": round((time.perf_counter() - started) * 1000, 2), "result": result}
    if isinstance(result, dict) and "error" in result:
        step["error"] = result["error"]
    return {"steps": state["steps"] + [step], "pending": None}


def _sources(steps: list) -> list[dict]:
    out = []
    for s in steps:
        if s["tool"] == "search_policy" and isinstance(s["result"], dict):
            out += [{"id": h["id"], "title": h["title"], "score": h["score"]}
                    for h in s["result"].get("results", []) if {"id", "title", "score"} <= h.keys()]
    return out


async def _finish_node(state: AgentState, config: RunnableConfig) -> AgentState:
    agent = {
        "tool_calls": len(state["steps"]),
        "llm_calls": state["llm_calls"],
        "transport": state["transport"],
        "steps": [{k: v for k, v in s.items() if k != "result"} for s in state["steps"]],
    }
    base = {"extracted": {}, "sources": _sources(state["steps"]), "usage": {"output_tokens": state["tokens"]},
            "requestId": state.get("request_id"), "agent": agent}
    d = state.get("decision")
    if state.get("failure") or not d:
        return {"response": {**base, "answer": "", "degraded": True,
                             "reason": state.get("failure") or "no_decision"}}
    return {"response": {**base, "answer": f"{d['action']} — {d['rationale']}".strip(),
                         "action": d["action"], "degraded": False}}


def _route(state: AgentState) -> str:
    return "act" if state.get("pending") else "finish"


def _build_graph():
    g = StateGraph(AgentState)
    g.add_node("plan", _plan_node)
    g.add_node("act", _act_node)
    g.add_node("finish", _finish_node)
    g.add_edge(START, "plan")
    g.add_conditional_edges("plan", _route, {"act": "act", "finish": "finish"})
    g.add_edge("act", "plan")
    g.add_edge("finish", END)
    return g.compile()


GRAPH = _build_graph()


async def run_escalation(query: str, context: dict, belief: dict, request_id, plan: Plan, call_tool: CallTool,
                         budget: AgentBudget = AgentBudget(), transport: str = "direct") -> dict:
    state = await GRAPH.ainvoke(
        {"query": query, "context": context or {}, "belief": belief or {}, "request_id": request_id,
         "transport": transport, "steps": [], "llm_calls": 0, "tokens": 0, "last_tokens": 0},
        config={"configurable": {"plan": plan, "call_tool": call_tool, "budget": budget},
                "recursion_limit": 4 * budget.max_tool_calls + 10},
    )
    return state["response"]
