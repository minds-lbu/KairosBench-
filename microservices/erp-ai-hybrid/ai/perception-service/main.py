"""
perception-service — Class C2's decision backend, the belief read model, and perception-mcp.

Reached ONLY through llm-gateway (invariant #2): the gateway routes request_class C2 here,
and C3 here first, escalating to rag-service when this service says ``escalate``.

  POST /v1/decide          decision request (same payload iot-ingest sends for C1, plus context)
  POST /v1/beliefs/frames  protocol-v1 envelope(s) → read model (tests, replays)
  POST /v1/beliefs/edge    fused belief from an edge fusion agent (FUSION_PLACEMENT=edge)
  GET  /v1/commands        active-sensing commands for the edge to forward to nodes
  POST /v1/tools/{name}    the perception tools over plain REST   (TOOL_TRANSPORT=direct)
  /mcp                     the same tools as perception-mcp       (TOOL_TRANSPORT=mcp)
  GET  /health

No torch, no TensorFlow: the trained model runs from its exported weights in numpy.
"""
from __future__ import annotations

import contextlib
import logging
import os
import threading
import time
from pathlib import Path

from typing import Any

from fastapi import Body, FastAPI, HTTPException

import kafka_consumer
from mcp_server import build_mcp
from tools import PerceptionTools
from perception import codec
from perception.commands import CommandLog
from perception.decide import DecideRequest, DecideService
from perception.features import Calibration
from perception.model import ShelfFusionModel, random_params
from perception.policy import EscalationPolicy
from perception.store import EdgeBelief, FrameStore

try:  # zero-code OTel in the container; absent in a bare test environment
    from opentelemetry import trace as _trace
except ImportError:  # pragma: no cover
    _trace = None

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("perception-service")

MODEL_PATH = Path(os.getenv("PERCEPTION_MODEL_PATH", str(Path(__file__).parent / "model" / "model.npz")))


def _load_model() -> ShelfFusionModel:
    if MODEL_PATH.exists():
        return ShelfFusionModel.load(MODEL_PATH)
    log.warning("no model at %s — serving an UNTRAINED placeholder; train with research/ml", MODEL_PATH)
    params, cfg = random_params(seed=0)
    return ShelfFusionModel(params, cfg)


model = _load_model()
cal = Calibration(
    unit_mass_g=float(os.getenv("IOT_UNIT_MASS_G", "48.0")),
    tare_g=float(os.getenv("IOT_TARE_G", "120.0")),
    tof_empty_mm=float(os.getenv("TOF_EMPTY_MM", "300.0")),
    tof_unit_height_mm=float(os.getenv("TOF_UNIT_HEIGHT_MM", "12.0")),
)
# τ is the experimental knob (ε(τ) is the measurement); the model card carries a default.
policy = EscalationPolicy(
    tau=float(os.getenv("ESCALATION_TAU", model.config.get("tau", 0.8))),
    conflict_threshold=float(os.getenv("CONFLICT_THRESHOLD", model.config.get("conflict_threshold", 50.0))),
)
store = FrameStore(history=model.config["history"])
# core: fuse here from telemetry.raw · edge: prefer beliefs fused on the Pi (fusion-agent)
FUSION_PLACEMENT = os.getenv("FUSION_PLACEMENT", "core").lower()
service = DecideService(model, store, policy, cal,
                        edge_belief_max_age_s=float(os.getenv("EDGE_BELIEF_MAX_AGE_S", "5")),
                        use_edge_beliefs=FUSION_PLACEMENT == "edge")
commands = CommandLog(min_interval_s=float(os.getenv("WAKE_MIN_INTERVAL_S", "10")))
tools = PerceptionTools(service, store, commands)
mcp = build_mcp(tools)
mcp_app = mcp.streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0")

_stop = threading.Event()


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
    if os.getenv("PERCEPTION_CONSUME", "true").lower() == "true" and os.getenv("KAFKA_BOOTSTRAP"):
        threading.Thread(target=kafka_consumer.run, args=(store, os.environ["KAFKA_BOOTSTRAP"], _stop),
                         name="telemetry-consumer", daemon=True).start()
    async with mcp.session_manager.run():
        yield
    _stop.set()


app = FastAPI(title="perception-service", lifespan=lifespan)


def _tag(body: dict) -> None:
    """Span attributes per repo convention (request_class, model.version), plus the
    fields the C3 analysis needs. Attributes on the auto-instrumented span — no new spans."""
    if _trace is None:
        return
    span = _trace.get_current_span()
    span.set_attribute("request_class", body["request_class"])
    span.set_attribute("model.version", body["model"]["version"])
    span.set_attribute("perception.frames_source", body["frames_source"])
    span.set_attribute("perception.escalate", body["escalate"])
    span.set_attribute("perception.confidence", body["confidence"])
    span.set_attribute("perception.read_model_lag_frames", body["read_model_lag_frames"])
    if body.get("reason"):
        span.set_attribute("perception.escalate_reason", body["reason"])


@app.post("/v1/decide")
def decide(payload: dict) -> dict:
    try:
        req = DecideRequest.from_payload(payload)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    body = service.decide(req)
    _tag(body)
    return body


@app.post("/v1/beliefs/frames")
def ingest_frames(payload: Any = Body(...)) -> dict:
    envelopes = payload if isinstance(payload, list) else [payload]
    accepted = sum(store.ingest(e, time.monotonic()) for e in envelopes if isinstance(e, dict))
    return {"accepted": accepted, "received": len(envelopes)}


@app.post("/v1/beliefs/edge", status_code=202)
def ingest_edge(payload: dict) -> dict:
    """A fused belief from an edge fusion agent: either plain floats (fused_mu/fused_logvar)
    or the budgeted codec form under ``belief`` (perception/codec.py)."""
    try:
        if "belief" in payload:
            mu, lv = codec.decode(payload["belief"])
            payload = {**payload, "fused_mu": mu.tolist(), "fused_logvar": lv.tolist()}
        belief = EdgeBelief(
            sku=str(payload["sku"]), fused_mu=list(payload["fused_mu"]), fused_logvar=list(payload["fused_logvar"]),
            conflict_d2=float(payload.get("conflict_d2", 0.0)), share=dict(payload.get("share", {})),
            present=list(payload.get("present", ["weight"])), now=dict(payload["now"]),
            encoder_version=str(payload["encoder_version"]), received_at=time.monotonic(),
            seq=payload.get("seq"),
        )
    except (KeyError, TypeError, ValueError) as e:
        raise HTTPException(status_code=400, detail=f"malformed edge belief: {e}")
    if len(belief.fused_mu) != model.config["d"] or "weight" not in belief.now:
        raise HTTPException(status_code=400, detail="edge belief does not match the served model")
    store.put_edge_belief(belief)
    return {"accepted": True}


@app.post("/v1/tools/{name}")
def call_tool(name: str, args: dict) -> dict:
    """REST twin of the MCP tools — same implementation (tools.py), different protocol."""
    return tools.call(name, args)


@app.get("/v1/commands")
def pending_commands(after: int = 0) -> dict:
    return {"commands": commands.after(after)}


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "model": {"version": model.config["version"], "untrained": model.config["version"] == "untrained",
                  "params": model.param_count(), "modalities": model.config["modalities"]},
        "policy": {"tau": policy.tau, "conflict_threshold": policy.conflict_threshold},
        "fusion_placement": FUSION_PLACEMENT,
        "store": store.stats(),
    }


# Last: the MCP app is mounted at the root and serves /mcp; every route above wins first.
app.mount("/", mcp_app)
