import json

from worker import error_result, handle_message, to_query_request


def test_to_query_request_applies_defaults():
    assert to_query_request({"query": "hi"}) == {"query": "hi", "mode": "answer", "requestId": None}
    assert to_query_request({"query": "hi", "mode": "extract", "requestId": "r1"}) == \
        {"query": "hi", "mode": "extract", "requestId": "r1"}


def test_handle_message_success_passes_query_request_to_pipeline():
    seen = {}

    def process(qr):
        seen["qr"] = qr
        return {"requestId": qr["requestId"], "answer": "done", "degraded": False}

    raw = json.dumps({"query": "return policy?", "mode": "answer", "requestId": "r7"}).encode()
    result = handle_message(raw, process)
    assert seen["qr"]["query"] == "return policy?"
    assert result["answer"] == "done"


def test_handle_message_reports_failure_but_keeps_correlation_id():
    def boom(qr):
        raise RuntimeError("rag down")

    raw = json.dumps({"requestId": "r9", "query": "x"}).encode()
    result = handle_message(raw, boom)
    assert result == {"requestId": "r9", "degraded": True, "error": "rag down"}


def test_handle_message_survives_malformed_json():
    seen = {}

    def process(qr):
        seen["qr"] = qr
        return {"requestId": qr["requestId"], "answer": "ok"}

    result = handle_message(b"{ not json", process)   # must not crash
    assert seen["qr"]["requestId"] is None             # malformed -> empty payload defaults
    assert result["answer"] == "ok"


def test_error_result_shape():
    assert error_result({"requestId": "r1"}, ValueError("nope")) == \
        {"requestId": "r1", "degraded": True, "error": "nope"}


def test_existing_async_bodies_are_unchanged():
    assert to_query_request({"query": "q", "mode": "answer", "requestId": "r"}) == \
        {"query": "q", "mode": "answer", "requestId": "r"}


def test_escalation_fields_are_forwarded_when_present():
    body = to_query_request({"query": "q", "mode": "escalate", "requestId": "r", "request_class": "C3",
                             "context": {"sku": "SKU-900"}, "belief": {"action": "ADJUST"}})
    assert body["context"] == {"sku": "SKU-900"} and body["belief"] == {"action": "ADJUST"}


def test_consumer_starts_from_earliest_when_the_group_has_no_committed_offset():
    # On a fresh stack the worker subscribes before llm-gateway's first publish creates
    # assist.requests. With "latest" the group then joins AFTER offset 0, the first async
    # request is never processed, and the caller polls PENDING forever — a B6 timeout
    # that is an artifact of the race, not of the architecture. "earliest" applies only
    # while the group has no committed offset, so restarts still resume from the commit.
    from worker import consumer_config

    cfg = consumer_config("kafka:9092")
    assert cfg == {"bootstrap.servers": "kafka:9092", "group.id": "rag-worker",
                   "auto.offset.reset": "earliest"}
