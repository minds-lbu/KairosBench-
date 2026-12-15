"""
The C2 decide use case (application layer).

Input: the same decision request iot-ingest sends llm-gateway for C1, plus the structured
``context`` it attaches for C2/C3 (sku, belief, observation, history, persistence, seq).

Evidence, in order of preference:
  1. a fresh edge-fused belief whose encoder version matches ours  (FUSION_PLACEMENT=edge)
  2. raw frames from the read model, caught up to the request's seq if the consumer lags
  3. the observation history in the request — exactly what C1 gets — weight only

The response keeps the shape llm-gateway and iot-ingest already parse (``answer`` with
the action token first, ``degraded``), and adds the structured decision.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

import numpy as np

from perception.features import (Calibration, FeatureSpec, context, featurize, frames_from_observations,
                                 stack)
from perception.model import ShelfFusionModel
from perception.policy import EscalationPolicy
from perception.store import EdgeBelief, FrameStore  # noqa: F401  (EdgeBelief is part of this contract)


@dataclass(frozen=True)
class DecideRequest:
    sku: str
    believed_units: float
    observed_units: float
    persisted_s: float
    recent_observations: list
    seq: int | None
    request_class: str
    request_id: str | None

    @classmethod
    def from_payload(cls, payload: dict) -> "DecideRequest":
        ctx = payload.get("context")
        if not isinstance(ctx, dict) or not ctx.get("sku"):
            raise ValueError("C2/C3 requests need a structured 'context' with at least a sku")
        try:
            observed = float(ctx.get("observed_units"))
            believed = float(ctx.get("believed_units"))
        except (TypeError, ValueError) as e:
            raise ValueError("context needs numeric believed_units and observed_units") from e
        seq = ctx.get("seq")
        return cls(
            sku=str(ctx["sku"]),
            believed_units=believed,
            observed_units=observed,
            persisted_s=float(ctx.get("persisted_ms") or 0) / 1000.0,
            recent_observations=[float(x) for x in (ctx.get("recent_observations") or [])],
            seq=int(seq) if seq is not None else None,
            request_class=str(payload.get("request_class") or "C2"),
            request_id=payload.get("requestId"),
        )


class DecideService:
    def __init__(self, model: ShelfFusionModel, store: FrameStore, policy: EscalationPolicy,
                 cal: Calibration, edge_belief_max_age_s: float = 5.0,
                 clock: Callable[[], float] | None = None, use_edge_beliefs: bool = True):
        self.model = model
        self.store = store
        self.policy = policy
        self.cal = cal
        self.spec = FeatureSpec(history=model.config["history"], persist_scale_s=model.config["persist_scale_s"])
        self.edge_belief_max_age_s = edge_belief_max_age_s
        self.clock = clock or time.monotonic
        #: FUSION_PLACEMENT: "edge" prefers beliefs fused next to the sensors; "core" ignores
        #: them even when an edge agent is running, so the two arms stay clean.
        self.use_edge_beliefs = use_edge_beliefs

    # ------------------------------------------------------------ evidence

    def _edge(self, req: DecideRequest) -> tuple[EdgeBelief | None, str | None]:
        if not self.use_edge_beliefs:
            return None, None
        b = self.store.edge_belief(req.sku)
        if b is None:
            return None, None
        if b.encoder_version != self.model.config["version"]:
            # Latents from a different training run live in a different space.
            return None, "encoder_version_mismatch"
        if self.clock() - b.received_at > self.edge_belief_max_age_s:
            return None, "stale"
        return b, None

    def _frames(self, req: DecideRequest) -> tuple[list[dict], str, int]:
        frames = self.store.window(req.sku)
        if not frames:
            history = req.recent_observations or [req.observed_units]
            return frames_from_observations(history, self.cal), "request_history", 0
        lag = 0
        last = self.store.latest_seq(req.sku)
        if req.seq is not None and last is not None and req.seq > last:
            # The consumer has not seen the envelope this decision is about yet: carry the
            # other streams forward and put the request's own observation last.
            lag = req.seq - last
            grams = self.cal.tare_g + req.observed_units * self.cal.unit_mass_g
            frames = frames + [{**frames[-1], "weight": grams, "seq": req.seq}]
        return frames, "read_model", lag

    # ------------------------------------------------------------ use case

    def decide(self, req: DecideRequest) -> dict:
        modalities = self.model.config["modalities"]
        belief, rejected = self._edge(req)
        if belief is not None:
            ctx = context([belief.now], req.believed_units, req.persisted_s, self.cal, self.spec)[None]
            probs = self.model.head(np.asarray([belief.fused_mu], dtype=np.float64), ctx)[0]
            decision = self.policy.decide_from(probs, belief.conflict_d2, belief.share, belief.present)
            source, lag = "edge_belief", 0
        else:
            frames, source, lag = self._frames(req)
            feats = featurize(frames, req.believed_units, req.persisted_s, self.cal, self.spec)
            decision = self.policy.decide(self.model.forward(stack([feats])), 0, modalities)

        body = {
            **decision.to_dict(),
            "answer": decision.answer(),
            "degraded": False,
            "request_class": req.request_class,
            "requestId": req.request_id,
            "sources": [],
            "usage": {},
            "frames_source": source,
            "read_model_lag_frames": lag,
            "model": {"version": self.model.config["version"], "history": self.spec.history,
                      "tau": self.policy.tau, "conflict_threshold": self.policy.conflict_threshold},
        }
        if rejected:
            body["edge_belief_rejected"] = rejected
        return body
