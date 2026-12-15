#!/usr/bin/env python3
"""
Benchmark 2 + RQ1/RQ3: derive architecture metrics from Tempo traces.

Per request class, computes:
  - service hops        (unique service.name per trace)
  - trace depth         (max parent-child chain length)
  - span count / RPCs   (client+server span pairs)
  - critical path (ms)  (root span duration)
Outputs a CSV suitable for the paper's dependency-complexity table.

Usage:
  python3 trace_metrics.py --tempo http://localhost:3200 \
      --service api-gateway --limit 200 --out results/b2_metrics.csv
"""
import argparse
import csv
import statistics as stats
import sys

import requests


def search_traces(tempo, service, limit):
    q = f'{{ resource.service.name = "{service}" }}'
    r = requests.get(f"{tempo}/api/search", params={"q": q, "limit": limit}, timeout=30)
    r.raise_for_status()
    return [t["traceID"] for t in r.json().get("traces", [])]


def fetch_trace(tempo, trace_id):
    r = requests.get(f"{tempo}/api/traces/{trace_id}", timeout=30)
    r.raise_for_status()
    return r.json()


def analyze(trace):
    spans, services = {}, set()
    for batch in trace.get("batches", []):
        svc = next((a["value"].get("stringValue") for a in
                    batch.get("resource", {}).get("attributes", [])
                    if a["key"] == "service.name"), "unknown")
        services.add(svc)
        for ss in batch.get("scopeSpans", []):
            for sp in ss.get("spans", []):
                spans[sp["spanId"]] = {
                    "parent": sp.get("parentSpanId", ""),
                    "start": int(sp["startTimeUnixNano"]),
                    "end": int(sp["endTimeUnixNano"]),
                }

    def depth(span_id, seen=frozenset()):
        parent = spans.get(span_id, {}).get("parent", "")
        if not parent or parent not in spans or span_id in seen:
            return 1
        return 1 + depth(parent, seen | {span_id})

    max_depth = max((depth(s) for s in spans), default=0)
    roots = [s for s in spans.values() if not s["parent"] or s["parent"] not in spans]
    critical_ms = max(((r["end"] - r["start"]) / 1e6 for r in roots), default=0.0)
    return {"services": len(services), "spans": len(spans),
            "depth": max_depth, "critical_path_ms": round(critical_ms, 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tempo", default="http://localhost:3200")
    ap.add_argument("--service", default="api-gateway")
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--out", default="results/b2_metrics.csv")
    args = ap.parse_args()

    trace_ids = search_traces(args.tempo, args.service, args.limit)
    if not trace_ids:
        sys.exit("No traces found — generate load first.")

    rows = [analyze(fetch_trace(args.tempo, tid)) | {"traceID": tid} for tid in trace_ids]
    with open(args.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)

    for metric in ("services", "spans", "depth", "critical_path_ms"):
        vals = [r[metric] for r in rows]
        print(f"{metric:>18}: mean={stats.mean(vals):.2f} "
              f"median={stats.median(vals):.2f} max={max(vals)}")
    print(f"\n{len(rows)} traces -> {args.out}")


if __name__ == "__main__":
    main()
