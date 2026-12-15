"""
erp-read and knowledge tools — ONE implementation, served as REST and as MCP (main.py).

The anti-corruption layer for the escalation agent: foreign JSON from inventory-service
and knowledge-service is cut down to the fields an agent needs and size-bounded, so a
large ledger cannot flood an LLM context.

Read-only by construction. There is no write tool in the runtime plane: agents propose,
the ERP disposes (iot-ingest posts the decision through its own write path).

RBAC: the caller's principal is forwarded as ``X-ERP-Principal`` so the ERP side can
scope it. Enforcement is Phase 6 (docs/design/rbac-knowledge.md); until then this is
attribution only, and the C-class principal is the machine principal of iot-ingest.
"""
from __future__ import annotations

import httpx

MAX_LEDGER_ROWS = 20
MAX_HITS = 8


class ErpReadTools:
    def __init__(self, http: httpx.Client, inventory_url: str):
        self.http, self.url = http, inventory_url.rstrip("/")

    def get_stock(self, sku: str, principal: str = "machine:iot-ingest") -> dict:
        r = self.http.get(f"{self.url}/stock/{sku}", headers={"X-ERP-Principal": principal})
        if r.status_code == 404:
            return {"error": f"unknown sku {sku}"}
        r.raise_for_status()
        s = r.json()
        keep = ("sku", "quantity", "onHand", "available", "reserved", "warehouse", "reorderThreshold")
        return {k: s[k] for k in keep if k in s}

    def get_ledger(self, sku: str, limit: int = 10, principal: str = "machine:iot-ingest") -> dict:
        r = self.http.get(f"{self.url}/stock/{sku}/ledger", headers={"X-ERP-Principal": principal})
        if r.status_code == 404:
            return {"error": f"unknown sku {sku}"}
        r.raise_for_status()
        rows = r.json() if isinstance(r.json(), list) else []
        n = max(1, min(int(limit), MAX_LEDGER_ROWS))
        return {"sku": sku, "movements": rows[-n:], "total": len(rows)}


class KnowledgeTools:
    def __init__(self, http: httpx.Client, knowledge_url: str):
        self.http, self.url = http, knowledge_url.rstrip("/")

    def search_policy(self, query: str, k: int = 3) -> dict:
        r = self.http.post(f"{self.url}/search", json={"query": query, "top_k": max(1, min(int(k), MAX_HITS))})
        r.raise_for_status()
        hits = r.json().get("results", [])
        return {"results": [{"id": h["id"], "title": h["title"], "score": h["score"], "text": h["text"]}
                            for h in hits]}


class ToolHost:
    """Name → implementation, for the REST twin."""

    def __init__(self, erp: ErpReadTools, knowledge: KnowledgeTools):
        self.fns = {"get_stock": erp.get_stock, "get_ledger": erp.get_ledger,
                    "search_policy": knowledge.search_policy}

    def call(self, name: str, args: dict) -> dict:
        fn = self.fns.get(name)
        if fn is None:
            return {"error": f"unknown tool {name}"}
        try:
            return fn(**args)
        except TypeError as e:
            return {"error": f"bad arguments for {name}: {e}"}
        except httpx.HTTPError as e:
            return {"error": f"{name} upstream failure: {e.__class__.__name__}"}
