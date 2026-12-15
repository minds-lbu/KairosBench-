"""
The belief read model: recent sensor frames per SKU, plus edge-fused beliefs.

Fed by the Kafka consumer (telemetry.raw, raw placement) or by the edge fusion agent
(edge placement). Read by the decide use case and by perception-mcp. Thread-safe —
the consumer thread writes while HTTP and MCP threads read.

Duplicates and reordered envelopes are dropped by ``seq``: a product of experts counts a
duplicated message twice, so dedupe is a correctness requirement for fusion.
"""
from __future__ import annotations

import threading
from collections import OrderedDict, deque
from dataclasses import dataclass, field

TRUSTED = {"ok"}


@dataclass(frozen=True)
class EdgeBelief:
    """A fused posterior computed next to the sensors (FUSION_PLACEMENT=edge)."""

    sku: str
    fused_mu: list
    fused_logvar: list
    conflict_d2: float
    share: dict
    present: list
    #: Latest raw readings — the core needs them to compute the belief context.
    now: dict
    encoder_version: str
    received_at: float
    seq: int | None = None


@dataclass
class _Lane:
    frames: deque
    last_seq: int | None = None


@dataclass
class FrameStore:
    history: int
    max_skus: int = 10_000
    _lanes: "OrderedDict[str, _Lane]" = field(default_factory=OrderedDict)
    _edge: dict = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _stats: dict = field(default_factory=lambda: {"ingested": 0, "dropped_duplicates": 0, "edge_beliefs": 0})

    def ingest(self, envelope: dict, now_s: float) -> bool:
        """Add one protocol-v1 envelope. False if it carried no SKU or was a duplicate."""
        sku = envelope.get("sku")
        if not sku:
            return False
        seq = envelope.get("seq")
        frame: dict = {"t": now_s, "seq": seq}
        for r in envelope.get("readings") or []:
            if not isinstance(r, dict) or str(r.get("quality", "ok")).lower() not in TRUSTED:
                continue
            v = r.get("value")
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                frame[str(r.get("stream"))] = float(v)
        if "weight" not in frame:
            return False
        with self._lock:
            lane = self._lanes.get(sku)
            if lane is None:
                lane = self._lanes[sku] = _Lane(frames=deque(maxlen=self.history))
                while len(self._lanes) > self.max_skus:
                    self._lanes.popitem(last=False)
            if seq is not None and lane.last_seq is not None and seq <= lane.last_seq:
                self._stats["dropped_duplicates"] += 1
                return False
            lane.frames.append(frame)
            lane.last_seq = seq if seq is not None else lane.last_seq
            self._stats["ingested"] += 1
            return True

    def window(self, sku: str) -> list[dict]:
        with self._lock:
            lane = self._lanes.get(sku)
            return [dict(f) for f in lane.frames] if lane else []

    def latest_seq(self, sku: str) -> int | None:
        with self._lock:
            lane = self._lanes.get(sku)
            return lane.last_seq if lane else None

    def put_edge_belief(self, belief: EdgeBelief) -> None:
        with self._lock:
            self._edge[belief.sku] = belief
            self._stats["edge_beliefs"] += 1

    def edge_belief(self, sku: str) -> EdgeBelief | None:
        with self._lock:
            return self._edge.get(sku)

    def skus(self) -> list[str]:
        with self._lock:
            return list(self._lanes)

    def stats(self) -> dict:
        with self._lock:
            return {**self._stats, "skus": len(self._lanes)}
