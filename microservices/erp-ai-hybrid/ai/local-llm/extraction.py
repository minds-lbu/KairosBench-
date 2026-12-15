"""
Class A' order-id extraction for the real-LLM path (domain logic, no framework).

Semantics (a methodology feature): the order id must come from the user's
QUESTION, never the retrieved context. Prefer the model's structured JSON answer;
fall back to the first integer in the query. Kept pure so the A' contract can be
pinned by tests independently of the LLM backend.
"""
import json
import re

_NULLISH = ("null", "none", "")


def first_json(text: str):
    """The first {...} object in ``text``, parsed; None if absent/malformed."""
    m = re.search(r"\{.*\}", text or "", re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def extract_order_id(text: str, query: str) -> dict:
    obj = first_json(text)
    if obj is not None:
        oid = obj.get("orderId", obj.get("order_id"))
        if oid is not None and str(oid).strip().lower() not in _NULLISH:
            try:
                return {"orderId": str(int(str(oid).strip()))}
            except ValueError:
                pass
    q = re.search(r"\d+", query or "")
    return {"orderId": q.group(0)} if q else {}
