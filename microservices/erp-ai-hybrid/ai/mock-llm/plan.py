"""
Scripted agent planning (domain logic, no framework) — mock-llm's `plan` mode.

A real planner decides which tool to call next; this one follows a fixed script from
MOCK_PLAN, so a C3 run's tool sequence — and therefore its hop count and LLM-call count
— is exactly reproducible. Latency still comes from the calibrated lognormal model, once
per planning step, which is the cost structure of a real tool-using agent.

The final answer follows the small model's proposal (``default_action``). With mock-llm,
C3's accuracy therefore equals C2's by construction: the mock measures what escalation
COSTS; what it is WORTH needs the real-LLM (local-llm) appendix runs. Nothing here may
read the oracle — it sees only what the decision path sends it.
"""
from __future__ import annotations

SAFE_ACTION = "FLAG_FOR_COUNT"


def parse_plan(value: str) -> list[str]:
    return [t.strip() for t in (value or "").split(",") if t.strip()]


def scripted_step(plan: list[str], step: int, offered: list[str], default_action: str | None) -> dict:
    """The planner's output for planning step ``step`` (0-based): the next scripted tool
    the caller actually offered, or the final decision once the script is exhausted."""
    usable = [t for t in plan if t in set(offered)]
    if step < len(usable):
        return {"tool": usable[step], "args": {}}
    return {"final": {"action": default_action or SAFE_ACTION,
                      "rationale": "scripted plan complete; the evidence gathered does not overturn "
                                   "the small model's proposal"}}
