"""
Edge fusion agent — the Tier-1 (Raspberry Pi) placement of C2's sensing half.

For every envelope it runs, next to the sensors, everything that does not need the ERP's
ledger: the belief-free modality encoders, the product of experts, the conflict test and
the precision shares. It sends the core one budgeted fused belief instead of raw frames.
The belief-dependent half (context + head) stays at the core, where the ledger lives —
which is exactly why the encoders were made belief-free.

Placement changes where fusion runs, not what it decides: unbudgeted, the core decides
identically from this belief or from the raw frames (tests/test_agent.py pins that).
What placement DOES change — latency, bytes on the uplink, behaviour under packet loss —
is the FUSION_PLACEMENT finding.

Separate process from edge-agent on purpose (as ble-bridge is): edge-agent's dedupe and
triage contract stays untouched, and this agent can be switched off without touching
the measured WiFi/MQTT path. Pure: no MQTT or HTTP here (main.py is the adapter).
"""
from __future__ import annotations

import numpy as np

from perception import codec
from perception.features import Calibration, encoder_inputs
from perception.fusion import conflict, poe, precision_share
from perception.model import ShelfFusionModel
from perception.store import FrameStore

NOW_STREAMS = ("weight", "tof_mm", "temp_c")


class FusionAgent:
    def __init__(self, model: ShelfFusionModel, cal: Calibration, budget_bytes: int | None = 32):
        self.model, self.cal = model, cal
        self.history = model.config["history"]
        self.store = FrameStore(history=self.history)
        self.bits = codec.bits_for_budget(budget_bytes, values=2 * model.config["d"])
        self._stats = {"received": 0, "dropped": 0, "beliefs": 0, "wire_bytes": 0}

    def observe(self, envelope: dict, now_s: float) -> dict | None:
        """One envelope in; the fused belief for its shelf out (None if dropped)."""
        self._stats["received"] += 1
        if not self.store.ingest(envelope, now_s):
            self._stats["dropped"] += 1
            return None
        sku = envelope["sku"]
        frames = self.store.window(sku)
        enc = encoder_inputs(frames, self.cal, self.history)
        batch = {k: np.asarray(v)[None] if np.ndim(v) else np.asarray([[v]]) for k, v in enc.items()}
        mu, lv = self.model.encode(batch)
        present = batch["present"].astype(np.float64)
        fused_mu, fused_lv = poe(mu, lv, present)
        d2, _ = conflict(mu, lv, present, float("inf"))
        share = precision_share(lv, present)[0]
        modalities = self.model.config["modalities"]
        size = codec.wire_bytes(self.model.config["d"], self.bits)
        self._stats["beliefs"] += 1
        self._stats["wire_bytes"] += size
        return {
            "sku": sku,
            "seq": envelope.get("seq"),
            "belief": codec.encode(fused_mu[0], fused_lv[0], self.bits),
            "conflict_d2": float(d2[0]),
            "share": {m: float(s) for m, s in zip(modalities, share)},
            "present": [m for m, on in zip(modalities, present[0]) if on > 0],
            "now": {k: frames[-1][k] for k in NOW_STREAMS if k in frames[-1]},
            "encoder_version": self.model.config["version"],
            "wire_bytes": size,
        }

    def stats(self) -> dict:
        return {**self._stats, "bits": self.bits}
