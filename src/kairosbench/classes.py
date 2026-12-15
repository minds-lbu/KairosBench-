"""Request-class characterisation: `kb classes <app>`.

Three of the paper's tables are about request classes rather than about faults,
and all three are answered by the same measurement: drive one class, then read
back the traces it produced.

    tab:topology   services traversed, call-graph depth, remote calls, and the
                   division of the critical path between network and application
    tab:tax        the latency distribution of a model path against the
                   deterministic path it replaces
    tab:cost       spans and serialised bytes emitted per request

Two properties of this measurement decide what it can support, and both are
reported rather than assumed.

**The network share is only identifiable where client spans exist.** The
decomposition subtracts a server span's duration from its caller's client span.
Where a callee is uninstrumented -- a database, a broker, a model endpoint --
there is no server span to subtract, and attributing the whole client span to
network would overstate it badly. Those spans are counted separately and
reported as the unmatched fraction; where it is large, the network column is an
upper bound and says so. Where an application emits no client spans at all, the
column is not reported for it.

**Latency here is client-side.** It includes the harness's own request path,
which is a constant across the classes being compared and cancels in the ratio
that H4 asks for. It is not the same quantity as a server-side percentile and
is never pooled with one.
"""

from __future__ import annotations

import json
import statistics
import time
import urllib.error
import urllib.request
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from .backends import Tempo
from .metrics import from_trace, telemetry_cost

ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# driving one class
# ---------------------------------------------------------------------------

def fire(url: str, method: str, body: str | None, timeout: float) -> tuple[bool, float]:
    data = body.encode() if body and method != "GET" else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json"} if data else {})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read()
            return True, (time.perf_counter() - t0) * 1000.0
    except Exception:
        return False, (time.perf_counter() - t0) * 1000.0


def percentiles(values: list[float]) -> dict:
    """p50/p95/p99 and the interquartile range, as tab:tax reports them."""
    if not values:
        return {"n": 0}
    ordered = sorted(values)

    def q(p: float) -> float:
        if len(ordered) == 1:
            return ordered[0]
        idx = p * (len(ordered) - 1)
        lo, hi = int(idx), min(int(idx) + 1, len(ordered) - 1)
        return ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo)

    return {
        "n": len(ordered),
        "p50": round(q(0.50), 1),
        "p95": round(q(0.95), 1),
        "p99": round(q(0.99), 1),
        "iqr": round(q(0.75) - q(0.25), 1),
        "min": round(ordered[0], 1),
        "max": round(ordered[-1], 1),
        "mean": round(statistics.fmean(ordered), 1),
    }


def drive(rc, base: str, requests_n: int, warmup: int,
          timeout: float) -> dict:
    """Warm up, then time `requests_n` requests of one class."""
    url = f"{base}:{rc.port}{rc.path}" if "://" in base else f"http://{base}:{rc.port}{rc.path}"
    body = " ".join((rc.body or "").split()) or None

    for _ in range(warmup):
        fire(url, rc.method, body, timeout)

    started = time.time()
    latencies: list[float] = []
    failures = 0
    for _ in range(requests_n):
        ok, ms = fire(url, rc.method, body, timeout)
        if ok:
            latencies.append(ms)
        else:
            failures += 1
    ended = time.time()

    return {
        "class": rc.id,
        "ai_class": rc.ai_class,
        "url": url,
        "method": rc.method,
        "warmup": warmup,
        "requested": requests_n,
        "failures": failures,
        "started": started,
        "ended": ended,
        "client_latency_ms": percentiles(latencies),
    }


# ---------------------------------------------------------------------------
# reading the traces back
# ---------------------------------------------------------------------------

def trace_metrics(tempo: Tempo, query: str, window: tuple[float, float],
                  rc_id: str, ai_class: str, limit: int,
                  settle_s: float = 20.0, retries: int = 3) -> dict:
    """Aggregate TraceMetrics over the traces one class produced.

    Medians rather than means: a trace that hit a cold cache or a garbage
    collection is not representative, and with a few dozen traces one of them
    usually did.
    """
    start, end = window
    # Tempo does not answer for a trace the instant its last span arrives: the
    # spans are batched by the exporter, then flushed by the ingester. Querying
    # immediately returns nothing, or returns the trace with
    # "<root span not yet received>" and a missing root. Waiting is not
    # optional, and retrying is cheaper than reporting a class as untraced.
    for attempt in range(retries):
        time.sleep(settle_s if attempt == 0 else settle_s / 2)
        result = _sample(tempo, query, start, end, rc_id, ai_class, limit)
        if result.get("traces"):
            return result
    return result


def _sample(tempo: Tempo, query: str, start: float, end: float,
            rc_id: str, ai_class: str, limit: int) -> dict:
    try:
        # Searched with padding, then filtered exactly. Two request classes can
        # share a root span name -- a gateway that collapses routes to a
        # template gives `POST orders` to both the saga and the model lookup --
        # so the class a trace belongs to is decided by the window it started
        # in, and that decision has to be exact rather than padded.
        found = tempo.query(query, limit=limit * 4,
                            start=datetime.fromtimestamp(start - 10, timezone.utc),
                            end=datetime.fromtimestamp(end + 60, timezone.utc))
    except Exception as exc:
        return {"traces": 0, "error": str(exc)[:200]}

    in_window = []
    for summary in found:
        try:
            began = int(summary.get("startTimeUnixNano", 0)) / 1e9
        except (TypeError, ValueError):
            continue
        if start <= began <= end:
            in_window.append(summary)

    per: list[dict] = []
    for summary in in_window[:limit]:
        tid = summary.get("traceID")
        if not tid:
            continue
        try:
            trace = tempo.trace(tid)
            m = from_trace(trace, request_class=rc_id, ai_class=ai_class)
            spans, size = telemetry_cost(trace)
        except Exception:
            continue
        per.append({**asdict(m), "span_count_total": spans, "bytes": size,
                    "network_fraction": m.network_fraction})

    if not per:
        return {"traces": 0, "query": query,
                "searched": len(found), "in_window": len(in_window)}

    def med(key: str) -> float:
        vals = [p[key] for p in per if p.get(key) is not None]
        return round(statistics.median(vals), 3) if vals else float("nan")

    unmatched = sum(p["unmatched_client_spans"] for p in per)
    clients = sum(p["client_span_count"] for p in per)
    # With no client spans at all there is nothing to subtract a server span
    # from, so the split between network and application time is not
    # identifiable -- and reporting it as 0 % would say the application spends
    # no time on the network, which is a statement about the instrumentation
    # masquerading as one about the system.
    identifiable = clients > 0
    return {
        "traces": len(per),
        "query": query,
        "searched": len(found),
        "in_window": len(in_window),
        "service_hops": med("service_hops"),
        "trace_depth": med("trace_depth"),
        "client_spans": med("client_span_count"),
        "span_count": med("span_count"),
        "critical_path_ms": med("critical_path_ms"),
        "network_ms": med("network_ms") if identifiable else None,
        "network_fraction": med("network_fraction") if identifiable else None,
        "network_identifiable": identifiable,
        # The share of client spans with no matching server span, pooled over
        # the sampled traces. It bounds confidence in the network column.
        "unmatched_client_fraction": (round(unmatched / clients, 3)
                                      if identifiable else None),
        "bytes_per_request": med("bytes"),
        "spans_per_request": med("span_count_total"),
    }


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------

def characterise(app, class_ids: list[str], requests_n: int, warmup: int,
                 traces: int, timeout: float, out_dir: Path | None,
                 settle_s: float = 20.0, label: str = "") -> dict:
    wanted = [rc for rc in app.request_classes
              if not class_ids or rc.id in class_ids]
    if not wanted:
        raise RuntimeError(f"no matching request class in {app.id}")

    tempo = Tempo(app.backends.get("tempo", ""))
    queries = {rc.id: getattr(rc, "trace_query", None) or
               (app.raw.get("trace_queries", {}) or {}).get(rc.id)
               for rc in wanted}

    out = {
        "app": app.id,
        # What configuration this measurement describes. The telemetry-cost
        # column is a difference between two runs of the same classes, and a
        # pair of artefacts that do not say which is which cannot be checked.
        "label": label or "as-deployed",
        "recorded": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "requests_per_class": requests_n,
        "warmup_per_class": warmup,
        "classes": [],
    }

    for rc in wanted:
        print(f"\n-- {rc.id} ({rc.ai_class})  {rc.method} {rc.path}", flush=True)
        base = "http://localhost"
        result = drive(rc, base, requests_n, warmup, timeout)
        lat = result["client_latency_ms"]
        print(f"   client latency: p50 {lat.get('p50')} ms  p95 {lat.get('p95')} ms  "
              f"p99 {lat.get('p99')} ms  IQR {lat.get('iqr')}  "
              f"(n={lat.get('n')}, {result['failures']} failed)", flush=True)

        query = queries.get(rc.id)
        if query:
            print(f"   waiting {settle_s:.0f}s for spans to be queryable ...",
                  flush=True)
            tm = trace_metrics(tempo, query, (result["started"], result["ended"]),
                               rc.id, rc.ai_class, traces, settle_s=settle_s)
            result["traces"] = tm
            if tm.get("traces"):
                print(f"   traces: {tm['traces']} sampled | hops {tm['service_hops']} "
                      f"depth {tm['trace_depth']} rpcs {tm['client_spans']} | "
                      f"net {tm['network_fraction']} unmatched "
                      f"{tm['unmatched_client_fraction']} | "
                      f"{tm['spans_per_request']} spans, {tm['bytes_per_request']} B",
                      flush=True)
            else:
                print(f"   traces: none matched {query!r}", flush=True)
        else:
            result["traces"] = {"traces": 0, "reason": "no trace_query declared"}
            print("   traces: no trace_query declared for this class", flush=True)

        out["classes"].append(result)

    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "classes.json").write_text(json.dumps(out, indent=2),
                                              encoding="utf-8")
        print(f"\nwritten: {out_dir / 'classes.json'}")
    return out
