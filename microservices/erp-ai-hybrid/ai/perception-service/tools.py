"""
The perception tools — ONE implementation, two transports.

Served both as MCP tools (mcp_server.py, at /mcp) and as plain REST (main.py, at
/v1/tools/<name>). rag-service's escalation agent picks the transport with
TOOL_TRANSPORT=direct|mcp, so the A/B difference is the protocol and nothing else: same
host, same hop count, same server-side work.
"""
from __future__ import annotations

from perception.commands import CommandLog
from perception.decide import DecideRequest, DecideService
from perception.store import FrameStore


class PerceptionTools:
    def __init__(self, service: DecideService, store: FrameStore, commands: CommandLog):
        self.service, self.store, self.commands = service, store, commands
        self.cal = service.cal

    def explain(self, sku: str, believed_units: float, persisted_s: float = 0.0) -> dict:
        frames = self.store.window(sku)
        if not frames:
            return {"error": f"no recent telemetry for {sku}"}
        observed = (frames[-1]["weight"] - self.cal.tare_g) / self.cal.unit_mass_g
        req = DecideRequest(sku=sku, believed_units=float(believed_units), observed_units=observed,
                            persisted_s=float(persisted_s), recent_observations=[], seq=None,
                            request_class="tool", request_id=None)
        body = self.service.decide(req)
        keep = ("action", "confidence", "probs", "share", "conflict_d2", "conflicted", "present",
                "frames_source", "model")
        return {k: body[k] for k in keep}

    def history(self, sku: str, n: int = 16) -> dict:
        frames = self.store.window(sku)[-max(1, min(int(n), 64)):]
        rows = []
        for f in frames:
            row = {k: round(v, 4) for k, v in f.items() if k not in ("t", "seq") and isinstance(v, float)}
            row["seq"] = f.get("seq")
            row["weight_units"] = round((f["weight"] - self.cal.tare_g) / self.cal.unit_mass_g, 3)
            if "tof_mm" in f:
                row["tof_units"] = round((self.cal.tof_empty_mm - f["tof_mm"]) / self.cal.tof_unit_height_mm, 3)
            rows.append(row)
        return {"sku": sku, "frames": rows}

    def request_modality(self, sku: str, modality: str, seconds: int = 5) -> dict:
        return self.commands.wake(sku, modality, seconds)

    def call(self, name: str, args: dict) -> dict:
        """REST dispatch. Unknown tools and bad arguments are reported, not raised."""
        fn = {"explain": self.explain, "history": self.history, "request_modality": self.request_modality}.get(name)
        if fn is None:
            return {"error": f"unknown tool {name}"}
        try:
            return fn(**args)
        except TypeError as e:
            return {"error": f"bad arguments for {name}: {e}"}
