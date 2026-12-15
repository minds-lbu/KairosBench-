"""Grafana Tempo / TraceQL backend.

Source of every trace-derived metric in TraceMetrics: service hops, depth,
RPC counts, critical path, and the computation:communication split that RQ1
turns on.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import requests

from .base import Backend, BackendError


class Tempo(Backend):
    def health(self) -> bool:
        try:
            r = requests.get(f"{self.base_url}/ready", timeout=self.timeout_s)
            return r.status_code == 200
        except requests.RequestException:
            return False

    def query(self, expr: str, **kwargs: Any) -> list[dict]:
        """TraceQL search. Returns matching trace summaries."""
        start: datetime | None = kwargs.get("start")
        end: datetime | None = kwargs.get("end")
        limit: int = kwargs.get("limit", 1000)

        params: dict[str, Any] = {"q": expr, "limit": limit}
        if start is not None:
            params["start"] = int(start.timestamp())
        if end is not None:
            params["end"] = int(end.timestamp())

        try:
            r = requests.get(
                f"{self.base_url}/api/search", params=params, timeout=self.timeout_s
            )
            r.raise_for_status()
            return r.json().get("traces", [])
        except requests.RequestException as exc:
            raise BackendError(f"tempo search failed: {exc}") from exc

    def trace(self, trace_id: str) -> dict:
        """Fetch one complete trace by ID, for span-level analysis."""
        try:
            r = requests.get(
                f"{self.base_url}/api/traces/{trace_id}", timeout=self.timeout_s
            )
            r.raise_for_status()
            return r.json()
        except requests.RequestException as exc:
            raise BackendError(f"tempo trace {trace_id} failed: {exc}") from exc

    def service_graph(self) -> list[dict]:
        """Runtime call graph, for the coupling metrics (AIS / ADS).

        Note the paper-relevant subtlety: the RUNTIME graph derived here
        routinely diverges from the STATIC graph declared in compose files and
        client beans. Report the divergence rather than picking one -- it is
        one of the few places where a microservice architecture's documented
        shape and its actual shape can be compared directly.
        """
        return self.query('{ kind = server }')
