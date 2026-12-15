"""HTTP and MCP adapters of perception-service (TestClient + in-memory MCP client)."""
import asyncio
import json
import os

import pytest

pytest.importorskip("mcp")
os.environ["PERCEPTION_CONSUME"] = "false"
os.environ["FUSION_PLACEMENT"] = "edge"

from fastapi.testclient import TestClient  # noqa: E402
from mcp.client import Client  # noqa: E402

import main  # noqa: E402

CAL = main.cal


def envelope(seq, units=12.0, sku="SKU-900", **streams):
    readings = [{"stream": "weight", "value": CAL.tare_g + units * CAL.unit_mass_g, "unit": "g", "quality": "ok"}]
    readings += [{"stream": k, "value": v, "quality": "ok"} for k, v in streams.items()]
    return {"device_id": "shelf-a1", "sku": sku, "seq": seq, "readings": readings}


def decision_payload(sku="SKU-900", **ctx):
    return {"query": "Inventory discrepancy ...", "mode": "answer", "request_class": "C2",
            "context": {"sku": sku, "believed_units": 12, "observed_units": 11.0, "persisted_ms": 1000,
                        "recent_observations": [12.0, 11.0], **ctx}}


@pytest.fixture(scope="module")
def client():
    with TestClient(main.app) as c:
        yield c


def test_health_reports_the_served_model(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["model"]["params"] > 0
    assert set(body["policy"]) == {"tau", "conflict_threshold"}


def test_decide_answers_in_the_shape_iot_ingest_already_parses(client):
    body = client.post("/v1/decide", json=decision_payload(sku="SKU-950")).json()
    assert body["degraded"] is False
    assert body["answer"].split()[0] == body["action"]
    assert body["request_class"] == "C2"
    assert body["frames_source"] == "request_history"


def test_decide_without_context_is_a_client_error(client):
    r = client.post("/v1/decide", json={"query": "x", "request_class": "C2"})
    assert r.status_code == 400


def test_frames_feed_the_read_model_and_duplicates_are_dropped(client):
    r = client.post("/v1/beliefs/frames", json=[envelope(1, tof_mm=156.0), envelope(2, units=11.0, tof_mm=168.0),
                                                envelope(2, units=11.0, tof_mm=168.0)])
    assert r.json() == {"accepted": 2, "received": 3}
    body = client.post("/v1/decide", json=decision_payload(seq=2)).json()
    assert body["frames_source"] == "read_model" and "tof" in body["present"]


def test_edge_beliefs_must_match_the_served_model(client):
    bad = {"sku": "SKU-901", "fused_mu": [0.0] * 3, "fused_logvar": [0.0] * 3, "now": {"weight": 600.0},
           "encoder_version": main.model.config["version"]}
    assert client.post("/v1/beliefs/edge", json=bad).status_code == 400
    d = main.model.config["d"]
    good = {**bad, "fused_mu": [0.0] * d, "fused_logvar": [0.0] * d, "share": {"weight": 1.0}, "present": ["weight"]}
    assert client.post("/v1/beliefs/edge", json=good).status_code == 202
    body = client.post("/v1/decide", json=decision_payload(sku="SKU-901")).json()
    assert body["frames_source"] == "edge_belief"


def test_edge_beliefs_can_arrive_in_the_budgeted_codec_form(client):
    from perception import codec
    d = main.model.config["d"]
    payload = {"sku": "SKU-902", "belief": codec.encode([0.1] * d, [-1.0] * d, 4), "now": {"weight": 600.0},
               "share": {"weight": 1.0}, "present": ["weight"], "encoder_version": main.model.config["version"]}
    assert client.post("/v1/beliefs/edge", json=payload).status_code == 202
    assert client.post("/v1/decide", json=decision_payload(sku="SKU-902")).json()["frames_source"] == "edge_belief"


def test_mcp_endpoint_is_served_over_streamable_http(client):
    r = client.post("/mcp", headers={"Accept": "application/json, text/event-stream",
                                     "Content-Type": "application/json"},
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    assert r.status_code == 200, r.text
    names = {t["name"] for t in r.json()["result"]["tools"]}
    assert names == {"explain", "history", "request_modality"}


def _call(tool, args):
    async def go():
        async with Client(main.mcp) as c:
            r = await c.call_tool(tool, args)
            return r.is_error, json.loads(r.content[0].text)
    return asyncio.run(go())


def test_mcp_explain_and_history_read_the_same_model(client):
    client.post("/v1/beliefs/frames", json=[envelope(10, sku="SKU-960", units=11.0, tof_mm=168.0)])
    err, body = _call("explain", {"sku": "SKU-960", "believed_units": 12})
    assert not err and body["action"] in ("ADJUST", "FLAG_FOR_COUNT", "IGNORE")
    assert set(body["share"]) == {"weight", "tof", "imu"}
    err, hist = _call("history", {"sku": "SKU-960"})
    assert not err and hist["frames"][-1]["weight_units"] == pytest.approx(11.0)
    assert hist["frames"][-1]["tof_units"] == pytest.approx(11.0)


def test_the_rest_twin_returns_exactly_what_the_mcp_tool_returns(client):
    """TOOL_TRANSPORT=direct vs mcp must differ only in protocol."""
    client.post("/v1/beliefs/frames", json=[envelope(20, sku="SKU-961", units=11.0)])
    rest = client.post("/v1/tools/history", json={"sku": "SKU-961"}).json()
    _, via_mcp = _call("history", {"sku": "SKU-961"})
    assert rest == via_mcp
    assert "error" in client.post("/v1/tools/nope", json={}).json()


def test_mcp_explain_for_an_unknown_shelf_says_so():
    err, body = _call("explain", {"sku": "SKU-404", "believed_units": 1})
    assert "error" in body


def test_mcp_request_modality_is_bounded_and_rate_limited(client):
    err, first = _call("request_modality", {"sku": "SKU-970", "modality": "audio", "seconds": 60})
    assert first["accepted"] and first["command"]["seconds"] == 10
    _, second = _call("request_modality", {"sku": "SKU-970", "modality": "audio"})
    assert not second["accepted"] and second["reason"] == "rate_limited"
    cmds = client.get("/v1/commands").json()["commands"]
    assert any(c["sku"] == "SKU-970" for c in cmds)
