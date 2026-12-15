"""
rag-worker message handling (domain logic, stdlib-only — no Kafka/httpx).

Turns a raw assist.requests message into the query sent to the shared RAG
pipeline and, on failure, into a degraded response envelope that still carries
the correlation id so the caller's poll can complete. Pure and injectable so the
consume loop can be tested without a broker.
"""
import json


#: Forwarded only when present, so every existing async body (B6) is unchanged.
OPTIONAL_FIELDS = ("request_class", "context", "belief")


def consumer_config(bootstrap: str) -> dict:
    """
    Kafka consumer settings for assist.requests.

    ``earliest``, not ``latest``: on a fresh stack the worker subscribes before
    llm-gateway's first publish auto-creates the topic, so under ``latest`` the group
    joins after offset 0 and that request is never processed — the caller polls PENDING
    forever, and B6 records an async timeout caused by the start-up race rather than by
    the architecture. The reset policy applies only while the group has no committed
    offset, so a restarted worker still resumes from its last commit.
    """
    return {"bootstrap.servers": bootstrap, "group.id": "rag-worker", "auto.offset.reset": "earliest"}


def to_query_request(payload: dict) -> dict:
    out = {
        "query": payload.get("query", ""),
        "mode": payload.get("mode", "answer"),
        "requestId": payload.get("requestId"),
    }
    # Invariant #4: whatever the sync path can run, the worker can hand to the same
    # pipeline — including an escalation's context and belief.
    out.update({k: payload[k] for k in OPTIONAL_FIELDS if k in payload})
    return out


def error_result(payload: dict, exc: Exception) -> dict:
    return {"requestId": payload.get("requestId"), "degraded": True, "error": str(exc)}


def handle_message(raw: bytes, process) -> dict:
    """
    Parse ``raw`` (JSON bytes), run ``process(query_request)`` for the result, or
    return a degraded envelope if parsing/processing fails. ``process`` is the
    injectable call to the shared RAG pipeline (over HTTP in production).
    """
    try:
        payload = json.loads(raw or b"{}")
    except (ValueError, TypeError):
        payload = {}
    try:
        return process(to_query_request(payload))
    except Exception as e:  # noqa: BLE001 — failures are reported back on the response topic
        return error_result(payload, e)
