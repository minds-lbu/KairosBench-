"""
`plan` mode for the real LLM (domain logic, no framework): one planning step of the C3
escalation agent.

The model sees the question, the small model's belief and every tool result so far (the
``prompt`` rag-service builds) and must reply with ONE JSON object: a tool call, or the
final decision. Anything else — prose, an unoffered tool, an action outside the three —
is rejected, and rag-service treats the step as a failed LLM call. A guessed action
would become a real ERP write; refusing is the safe failure.
"""
from __future__ import annotations

from extraction import first_json

ACTIONS = ("ADJUST", "FLAG_FOR_COUNT", "IGNORE")


def plan_messages(prompt: str, tools: list[str]) -> list[dict]:
    system = (
        "You resolve inventory discrepancies for an ERP. A small sensor-fusion model has "
        "already proposed an action but was unsure, or its sensors disagreed. You may call "
        f"tools to gather evidence: {', '.join(tools)}. Reply with ONLY one JSON object, either "
        '{"tool": "<name>", "args": {...}} to call a tool, or '
        '{"final": {"action": "ADJUST|FLAG_FOR_COUNT|IGNORE", "rationale": "<one sentence>"}} '
        "to decide. Follow the inventory tolerance policy. Decide as soon as the evidence is sufficient."
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": prompt}]


def parse_plan_reply(text: str, tools: list[str]) -> dict | None:
    obj = first_json(text)
    if not isinstance(obj, dict):
        return None
    if "final" in obj and isinstance(obj["final"], dict):
        action = str(obj["final"].get("action", "")).strip().upper()
        if action not in ACTIONS:
            return None
        return {"final": {"action": action, "rationale": str(obj["final"].get("rationale", ""))[:400]}}
    if obj.get("tool") in tools:
        args = obj.get("args") if isinstance(obj.get("args"), dict) else {}
        return {"tool": obj["tool"], "args": args}
    return None
