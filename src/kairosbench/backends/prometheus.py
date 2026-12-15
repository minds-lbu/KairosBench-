"""Prometheus / PromQL backend."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import requests

from .base import Backend, BackendError


class Prometheus(Backend):
    """Reads metrics. Used by every SLI whose `source: prometheus`."""

    def health(self) -> bool:
        try:
            r = requests.get(f"{self.base_url}/-/ready", timeout=self.timeout_s)
            return r.status_code == 200
        except requests.RequestException:
            return False

    def query(self, expr: str, at: datetime | None = None, **kwargs: Any) -> list[dict]:
        """Instant query. Returns the raw `result` list."""
        params: dict[str, Any] = {"query": expr}
        if at is not None:
            params["time"] = at.timestamp()
        return self._get("/api/v1/query", params)

    def query_range(
        self,
        expr: str,
        start: datetime,
        end: datetime,
        step_s: int = 15,
    ) -> list[dict]:
        """Range query over an observation window."""
        return self._get(
            "/api/v1/query_range",
            {
                "query": expr,
                "start": start.timestamp(),
                "end": end.timestamp(),
                "step": f"{step_s}s",
            },
        )

    def _get(self, path: str, params: dict[str, Any]) -> list[dict]:
        try:
            r = requests.get(f"{self.base_url}{path}", params=params, timeout=self.timeout_s)
            r.raise_for_status()
            payload = r.json()
        except requests.RequestException as exc:
            raise BackendError(f"prometheus {path} failed: {exc}") from exc

        if payload.get("status") != "success":
            raise BackendError(f"prometheus returned {payload.get('status')}: {payload}")
        return payload["data"]["result"]
