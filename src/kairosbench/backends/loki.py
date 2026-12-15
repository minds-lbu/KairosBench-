"""Loki / LogQL backend."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import requests

from .base import Backend, BackendError


class Loki(Backend):
    def health(self) -> bool:
        try:
            r = requests.get(f"{self.base_url}/ready", timeout=self.timeout_s)
            return r.status_code == 200
        except requests.RequestException:
            return False

    def query(self, expr: str, **kwargs: Any) -> list[dict]:
        """LogQL range query over an observation window."""
        start: datetime | None = kwargs.get("start")
        end: datetime | None = kwargs.get("end")
        limit: int = kwargs.get("limit", 5000)

        params: dict[str, Any] = {"query": expr, "limit": limit}
        if start is not None:
            params["start"] = int(start.timestamp() * 1e9)  # Loki wants nanoseconds
        if end is not None:
            params["end"] = int(end.timestamp() * 1e9)

        try:
            r = requests.get(
                f"{self.base_url}/loki/api/v1/query_range",
                params=params,
                timeout=self.timeout_s,
            )
            r.raise_for_status()
            payload = r.json()
        except requests.RequestException as exc:
            raise BackendError(f"loki query failed: {exc}") from exc

        if payload.get("status") != "success":
            raise BackendError(f"loki returned {payload.get('status')}")
        return payload["data"]["result"]
