"""
The escalation policy — when C3 hands a decision from the small model to the LLM.

Two independent reasons, reported separately because they fail differently:

  low_confidence    max class probability below τ. τ is the knob you SET; the
                    escalation rate ε(τ) is what you MEASURE.
  modality_conflict two present modalities hold incompatible posteriors. Escalated
                    even when the fused answer is confident, because a product of
                    disagreeing experts is confidently wrong.

C2 computes the same Decision and simply ignores ``escalate``; only C3 acts on it.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

from perception.fusion import conflict, precision_share
from perception.model import Output


@dataclass(frozen=True)
class Decision:
    action: str
    confidence: float
    probs: dict
    share: dict
    conflict_d2: float
    conflicted: bool
    escalate: bool
    reason: str | None
    present: list

    def answer(self) -> str:
        """Free text in the shape iot-ingest already parses: the action token FIRST
        (LlmGatewayAdvisor takes the earliest one), then a rationale that names no
        other action."""
        carried = ", ".join(f"{m} {s:.0%}" for m, s in self.share.items() if s > 0)
        tail = f"; escalate: {self.reason}" if self.escalate else ""
        return (f"{self.action} — small multimodal model, p={self.confidence:.2f}; "
                f"evidence carried by {carried or 'the prior'}{tail}.")

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class EscalationPolicy:
    tau: float = 0.8
    conflict_threshold: float = 50.0

    def decide(self, out: Output, i: int, modalities: list[str]) -> Decision:
        """Decide from a full model output (per-modality posteriors available)."""
        d2, _ = conflict(out.mu[i:i + 1], out.logvar[i:i + 1], out.present[i:i + 1], float("inf"))
        share = precision_share(out.logvar[i:i + 1], out.present[i:i + 1])[0]
        return self.decide_from(out.probs[i], float(d2[0]),
                                {m: float(s) for m, s in zip(modalities, share)},
                                [m for m, on in zip(modalities, out.present[i]) if on > 0])

    def decide_from(self, probs: np.ndarray, conflict_d2: float, share: dict, present: list) -> Decision:
        """Decide from already-fused evidence — the path an edge-placed fusion agent feeds,
        where conflict and share were computed next to the sensors."""
        actions = ("ADJUST", "FLAG_FOR_COUNT", "IGNORE")
        k = int(np.argmax(probs))
        confidence = float(probs[k])
        conflicted = conflict_d2 > self.conflict_threshold
        reason = "modality_conflict" if conflicted else ("low_confidence" if confidence < self.tau else None)
        return Decision(
            action=actions[k], confidence=confidence,
            probs={a: float(p) for a, p in zip(actions, probs)},
            share=dict(share), conflict_d2=float(conflict_d2), conflicted=bool(conflicted),
            escalate=reason is not None, reason=reason, present=list(present),
        )
