"""Telemetry collection over an experiment window.

Pulls the three observability pillars plus the platform's own detections, and
bins them into fixed analysis cycles. The output is the sole input to scoring.

Discipline enforced here: when a signal cannot be retrieved, its value is None
and the reason is recorded. Nothing is defaulted, zero-filled, or interpolated.
A missing measurement must stay visibly missing all the way to the figure —
substituting a plausible number is how a placeholder becomes a result.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable

import requests

TIMEOUT = 30


# ── cycle binning ────────────────────────────────────────────────────────────

@dataclass
class Cycle:
    """One analysis cycle: the unit of classification for detection metrics."""

    index: int
    start: float  # epoch seconds
    end: float
    # feature family -> feature name -> value (or None if unavailable)
    features: dict[str, dict[str, float | None]] = field(default_factory=dict)
    # ground-truth label, assigned by run_experiment from the injection record
    is_fault: bool | None = None
    detections: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "start": self.start,
            "end": self.end,
            "features": self.features,
            "is_fault": self.is_fault,
            "detections": self.detections,
        }


def build_cycles(t_start: float, t_end: float, cycle_seconds: int) -> list[Cycle]:
    n = max(1, int(math.floor((t_end - t_start) / cycle_seconds)))
    return [
        Cycle(index=i,
              start=t_start + i * cycle_seconds,
              end=t_start + (i + 1) * cycle_seconds)
        for i in range(n)
    ]


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()


# ── Prometheus ───────────────────────────────────────────────────────────────

# Built from the metric names PrometheusScraperAdapter actually scrapes, plus
# cAdvisor CPU. Each entry: feature name -> PromQL with {svc} and {ns} slots.
# Which label identifies a service depends entirely on how Prometheus was told to
# scrape it, and picking wrong fails silently: the query parses, matches nothing,
# and the feature is absent for every cycle. On 2026-08-25 four of the five
# metrics below were scoped by `namespace,app` and returned zero series on a
# healthy cluster, leaving the detector three features out of fifteen -- all of
# them CPU -- and an RQ1 result of F1 0.00 that had nothing to do with detection.
#
# Under kube-prometheus-stack's ServiceMonitors, Micrometer series carry `job`
# (set to the service name) and often `namespace`, but not `app`. Under a static
# scrape config they may carry `app` instead. So the scopes are tried in order
# and the one that matched is recorded on the output.
METRIC_SCOPES = [
    ("namespace+job", 'namespace="{ns}",job="{svc}"'),
    ("job", 'job="{svc}"'),
    ("namespace+app", 'namespace="{ns}",app="{svc}"'),
    ("app", 'app="{svc}"'),
]

# {sel} is replaced by a scope above. Anything after it is metric-specific.
METRIC_QUERIES = {
    "request_rate": 'sum(rate(http_server_requests_seconds_count{{{sel}}}[1m]))',
    "mean_latency_s": (
        'sum(rate(http_server_requests_seconds_sum{{{sel}}}[1m]))'
        ' / clamp_min(sum(rate(http_server_requests_seconds_count'
        '{{{sel}}}[1m])), 0.001)'
    ),
    "error_rate": (
        'sum(rate(http_server_requests_seconds_count{{{sel},status=~"5.."}}[1m]))'
    ),
    "jvm_memory_bytes": 'sum(jvm_memory_used_bytes{{{sel},area="heap"}})',
}

# Container CPU comes from cAdvisor, not the application, so it is scoped by pod
# and always carries `namespace`. It is kept out of the scope search because its
# labels do not vary with how the app is scraped.
CPU_QUERY = (
    'sum(rate(container_cpu_usage_seconds_total'
    '{{namespace="{ns}",pod=~"{svc}.*",container!=""}}[1m]))'
)


def query_range(prometheus: str, promql: str, start: float, end: float,
                step: int) -> list[tuple[float, float]] | None:
    """Return [(epoch, value)] or None if the query could not be answered."""
    try:
        resp = requests.get(
            f"{prometheus}/api/v1/query_range",
            params={"query": promql, "start": start, "end": end, "step": step},
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        body = resp.json()
    except (requests.RequestException, ValueError):
        return None

    if body.get("status") != "success":
        return None
    result = body.get("data", {}).get("result", [])
    if not result:
        return []
    return [(float(ts), float(v)) for ts, v in result[0].get("values", [])]


def collect_metrics(prometheus: str, namespace: str, services: Iterable[str],
                    start: float, end: float, step: int) -> dict[str, Any]:
    """Per-service application and container metrics over [start, end].

    A feature is recorded as unavailable when no label scope matched it, which is
    a different thing from a query that failed. Both end up as None, but the
    reason is recorded -- an empty result on every scope means the metric is not
    being scraped, and that is a cluster configuration problem the run should
    surface rather than absorb.
    """
    out: dict[str, Any] = {"source": "prometheus", "series": {}, "unavailable": [],
                           "scopes_used": {}}
    for svc in services:
        out["series"][svc] = {}
        for feature, template in METRIC_QUERIES.items():
            matched = None
            for scope_name, scope in METRIC_SCOPES:
                sel = scope.format(ns=namespace, svc=svc)
                series = query_range(
                    prometheus, template.format(sel=sel), start, end, step
                )
                if series:
                    out["series"][svc][feature] = series
                    out["scopes_used"][f"{svc}.{feature}"] = scope_name
                    matched = scope_name
                    break
            if matched is None:
                # A filtered counter that matches nothing on a service which is
                # otherwise being scraped is a measured zero, not an absence: the
                # service served no 5xx in the window. Treating it as missing
                # drops error rate out of the feature matrix for every healthy
                # service, which is exactly when the fault classes that raise it
                # need it present as a baseline to move away from.
                base_matched = out["series"][svc].get("request_rate")
                if feature == "error_rate" and base_matched:
                    out["series"][svc][feature] = [(t, 0.0) for t, _ in base_matched]
                    out["scopes_used"][f"{svc}.{feature}"] = "zero (service scraped, no 5xx)"
                else:
                    out["series"][svc][feature] = None
                    out["unavailable"].append(f"{svc}.{feature}")

        series = query_range(
            prometheus, CPU_QUERY.format(ns=namespace, svc=svc), start, end, step
        )
        if series:
            out["series"][svc]["cpu_cores"] = series
            out["scopes_used"][f"{svc}.cpu_cores"] = "namespace+pod"
        else:
            out["series"][svc]["cpu_cores"] = None
            out["unavailable"].append(f"{svc}.cpu_cores")
    return out


# ── Loki ─────────────────────────────────────────────────────────────────────

# Per-service log features. `log_error_count` alone is not enough: in a healthy
# system there are no ERROR lines at all, so the feature is constant and the log
# pillar carries no information -- which makes RQ1's metrics-versus-metrics-plus-
# logs comparison a comparison against an empty column. Verified on 2026-08-25:
# the all-level query returned a series for every service and the ERROR-level
# query returned none.
#
# Total line rate is the feature that actually moves under the fault classes
# here: a latency injection slows the request loop and the log rate falls with
# it. WARN is kept separate because it precedes ERROR under degradation.
LOG_QUERIES = {
    "log_error_count": 'sum(count_over_time({{namespace="{ns}",app="{svc}"}}'
                       ' | json | level="ERROR" [1m]))',
    "log_warn_count": 'sum(count_over_time({{namespace="{ns}",app="{svc}"}}'
                      ' | json | level="WARN" [1m]))',
    "log_line_count": 'sum(count_over_time({{namespace="{ns}",app="{svc}"}} [1m]))',
}


def collect_logs(loki: str, namespace: str, services: Iterable[str],
                 start: float, end: float, step: int) -> dict[str, Any]:
    """Per-service log-volume features, matching promtail's label scheme.

    A query that succeeds and matches nothing yields **zeros**, not None. That
    distinction is the whole point: no ERROR lines in a window is a measurement
    -- the service logged no errors -- whereas an unreachable Loki is an absence
    of measurement. Collapsing the two, as this did, dropped the log family out
    of the feature matrix entirely and made `metrics_logs` and `all_three` report
    "no data" on a run where log collection was working perfectly.
    """
    out: dict[str, Any] = {"source": "loki", "series": {}, "unavailable": []}
    grid = [start + i * step for i in range(max(1, int((end - start) / step)))]

    for svc in services:
        out["series"][svc] = {}
        for feature, template in LOG_QUERIES.items():
            query = template.format(ns=namespace, svc=svc)
            try:
                resp = requests.get(
                    f"{loki}/loki/api/v1/query_range",
                    params={
                        "query": query,
                        "start": int(start * 1e9),
                        "end": int(end * 1e9),
                        "step": f"{step}s",
                    },
                    timeout=TIMEOUT,
                )
                resp.raise_for_status()
                result = resp.json().get("data", {}).get("result", [])
            except (requests.RequestException, ValueError, KeyError):
                out["series"][svc][feature] = None
                out["unavailable"].append(f"{svc}.{feature}")
                continue

            if result:
                out["series"][svc][feature] = [
                    (float(ts), float(v)) for ts, v in result[0].get("values", [])
                ]
            else:
                # Answered, matched nothing: a real zero across the window.
                out["series"][svc][feature] = [(t, 0.0) for t in grid]
    return out


# ── Tempo ────────────────────────────────────────────────────────────────────

TRACE_FEATURES = ("trace_count", "trace_error_count", "trace_p95_ms", "trace_mean_ms")


def _search_traces(tempo: str, svc: str, start: float, end: float,
                   limit: int) -> list[dict[str, Any]]:
    resp = requests.get(
        f"{tempo}/api/search",
        params={"tags": f"service.name={svc}", "start": int(start), "end": int(end),
                "limit": limit},
        timeout=TIMEOUT,
    )
    resp.raise_for_status()
    return resp.json().get("traces", []) or []


def _trace_aggregates(traces: list[dict[str, Any]]) -> dict[str, float | None]:
    durations = [float(t.get("durationMs", 0.0)) for t in traces if t.get("durationMs")]
    error_traces = sum(
        1 for t in traces
        if any(
            kv.get("key") == "error" and kv.get("value") in (True, "true")
            for kv in (t.get("spanSet", {}).get("attributes", []) or [])
        )
    )
    return {
        "trace_count": len(traces),
        "trace_error_count": error_traces,
        "trace_p95_ms": _percentile(durations, 95) if durations else None,
        "trace_mean_ms": (sum(durations) / len(durations)) if durations else None,
    }


def collect_traces(tempo: str, services: Iterable[str], start: float,
                   end: float, step: int | None = None) -> dict[str, Any]:
    """Trace and error-trace counts per service, over the window and per step.

    Tempo's search API returns trace metadata, not aggregates, so each figure is
    computed over the returned traces, capped by `limit`. The cap is recorded:
    if a query saturates it, the count is a lower bound and the service is
    listed as censored.

    `series` holds one aggregate per service over the whole window, which is
    what the RQ2 trace error-rate baseline ranks on. `cycle_series` holds the
    same aggregates per `step`-second sub-window starting at `start` -- the
    same grid build_cycles uses -- as (sub-window start, value) points, so RQ1
    can bin traces into cycles like metrics and logs. Previously only the window
    aggregate existed and was copied into every cycle: a column constant within
    each trial, which after per-trial standardisation carried no information,
    so the all-signal configuration could not gain from traces by construction.
    """
    limit = 1000
    out: dict[str, Any] = {
        "source": "tempo", "limit": limit, "step_seconds": step,
        "series": {}, "cycle_series": {}, "unavailable": [], "censored": [],
    }
    for svc in services:
        try:
            traces = _search_traces(tempo, svc, start, end, limit)
            out["series"][svc] = _trace_aggregates(traces)
            if len(traces) >= limit:
                out["censored"].append(svc)
        except (requests.RequestException, ValueError, KeyError):
            out["series"][svc] = {f: None for f in TRACE_FEATURES}
            out["unavailable"].append(f"{svc}.traces")
            continue

        if not step:
            continue
        per_step: dict[str, list[tuple[float, float]]] = {f: [] for f in TRACE_FEATURES}
        # Same arithmetic as build_cycles, so each point's timestamp equals its
        # cycle's start exactly and _mean_in bins it into that cycle.
        n = max(1, int(math.floor((end - start) / step)))
        try:
            for i in range(n):
                t = start + i * step
                sub = _search_traces(tempo, svc, t, t + step, limit)
                if len(sub) >= limit and svc not in out["censored"]:
                    out["censored"].append(svc)
                for f, v in _trace_aggregates(sub).items():
                    if v is not None:
                        per_step[f].append((t, float(v)))
        except (requests.RequestException, ValueError, KeyError):
            out["unavailable"].append(f"{svc}.traces.per_cycle")
            continue
        out["cycle_series"][svc] = per_step
    return out


def _percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("empty")
    k = (len(ordered) - 1) * (pct / 100.0)
    lo, hi = math.floor(k), math.ceil(k)
    if lo == hi:
        return ordered[int(k)]
    return ordered[lo] * (hi - k) + ordered[hi] * (k - lo)


# ── platform detections ──────────────────────────────────────────────────────

def _truncation(records: list[dict[str, Any]], start: float, limit: int,
                returned: int) -> dict[str, Any]:
    """Whether the service's own buffer dropped history the window needed.

    `returned >= limit` is not the test. The alerting service keeps a fixed-size
    ring buffer and the harness reads it after the window closes: it once held
    100 records against a 16-minute window that produced well over a thousand, so
    every record from inside the fault was already evicted -- and because 100 is
    less than the 500 the harness asked for, the read looked complete.

    The test that works is the age of the oldest record still there. If the
    buffer's oldest entry is newer than the start of the window, history was
    lost, whatever the counts say.
    """
    epochs = [r["_epoch"] for r in records if r.get("_epoch") is not None]
    oldest = min(epochs) if epochs else None
    return {
        "asked_for": limit,
        "returned": returned,
        "at_request_limit": returned >= limit,
        "oldest_record": _iso(oldest) if oldest is not None else None,
        # None when nothing came back at all: that is a different condition and
        # calling it "not truncated" would be a guess.
        "history_lost": None if oldest is None else oldest > start,
    }


def collect_detections(alerting: str, start: float, end: float,
                       limit: int = 20000) -> dict[str, Any]:
    """Incidents emitted by the platform itself, from the alerting service.

    These are the system under test's outputs. They are read, never synthesised.
    """
    try:
        resp = requests.get(
            f"{alerting}/api/v1/incidents", params={"limit": limit}, timeout=TIMEOUT
        )
        resp.raise_for_status()
        incidents = resp.json()
    except (requests.RequestException, ValueError):
        return {"source": "alerting-service", "available": False, "incidents": []}

    in_window = []
    for inc in incidents:
        ts = _incident_epoch(inc)
        if ts is not None and start <= ts <= end:
            inc = dict(inc)
            inc["_epoch"] = ts
            in_window.append(inc)

    all_stamped = [dict(i, _epoch=_incident_epoch(i)) for i in incidents]
    return {
        "source": "alerting-service",
        "available": True,
        "returned": len(incidents),
        "saturated": len(incidents) >= limit,
        "truncation": _truncation(all_stamped, start, limit, len(incidents)),
        "incidents": sorted(in_window, key=lambda i: i["_epoch"]),
    }


def collect_remediations(alerting: str, start: float, end: float,
                         limit: int = 20000) -> dict[str, Any]:
    """Autonomous remediation actions the platform took, from the same service.

    The paper reports an interval from confirmed fault time to first autonomous
    action. That is a different measurement from detection latency and cannot be
    derived from it: detection is an incident being raised, action is the
    remediation engine having done something about it, and the gap between them
    is the part a reader cares about. Nothing in the harness recorded it before.
    """
    for path in ("/api/v1/remediations", "/api/v1/actions"):
        try:
            resp = requests.get(f"{alerting}{path}", params={"limit": limit},
                                timeout=TIMEOUT)
            if resp.status_code == 404:
                continue
            resp.raise_for_status()
            actions = resp.json()
        except (requests.RequestException, ValueError):
            continue

        in_window = []
        for act in actions:
            ts = _incident_epoch(act)
            if ts is not None and start <= ts <= end:
                act = dict(act)
                act["_epoch"] = ts
                in_window.append(act)
        all_stamped = [dict(a, _epoch=_incident_epoch(a)) for a in actions]
        return {
            "source": f"alerting-service{path}",
            "available": True,
            "returned": len(actions),
            "saturated": len(actions) >= limit,
            "truncation": _truncation(all_stamped, start, limit, len(actions)),
            "actions": sorted(in_window, key=lambda a: a["_epoch"]),
        }

    return {"source": "alerting-service", "available": False,
            "reason": "no remediation endpoint answered", "actions": []}


# ── service call graph ───────────────────────────────────────────────────────

# Tempo's metrics-generator emits an edge counter per caller/callee pair. The
# edges are needed for the reachability restriction the paper's formulation
# describes: in a cascade every downstream service correlates with the origin,
# so a correlation ranker cannot separate them and the call direction is the
# only thing that can. Without this the cascade question is unanswerable, which
# is why the harness collected it nowhere before.
SERVICE_GRAPH_QUERY = "sum by (client, server) (rate(traces_service_graph_request_total[5m]))"


def collect_service_graph(prometheus: str, start: float, end: float
                          ) -> dict[str, Any]:
    """Directed caller -> callee edges observed in the window.

    Returns available=False rather than an empty graph when the query cannot be
    answered: an empty graph and an unavailable one lead to opposite conclusions
    about a cascade, and conflating them would let a missing signal read as a
    finding.
    """
    try:
        resp = requests.get(
            f"{prometheus}/api/v1/query",
            params={"query": SERVICE_GRAPH_QUERY, "time": end},
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        body = resp.json()
    except (requests.RequestException, ValueError):
        return {"source": "tempo/service-graph", "available": False,
                "reason": "query failed", "edges": []}

    if body.get("status") != "success":
        return {"source": "tempo/service-graph", "available": False,
                "reason": f"prometheus status {body.get('status')}", "edges": []}

    result = body.get("data", {}).get("result", [])
    if not result:
        # A successful query over a metric that does not exist returns an empty
        # result, which is indistinguishable at this layer from a cluster whose
        # services genuinely never call each other. Treating it as an available
        # empty graph would let the reachability restriction silently apply no
        # restriction at all, and the cascade analysis would then report "the
        # restriction does not resolve the tie" -- a finding about a method that
        # never ran. Verified against a live cluster, where this returned
        # available with zero edges before the check existed.
        return {"source": "tempo/service-graph", "available": False,
                "reason": "no traces_service_graph_request_total series; enable "
                          "Tempo's metrics-generator service-graph processor",
                "edges": []}

    edges = []
    for series in result:
        metric = series.get("metric", {})
        client, server = metric.get("client"), metric.get("server")
        if not client or not server or client == server:
            continue
        try:
            rate = float(series["value"][1])
        except (KeyError, IndexError, ValueError, TypeError):
            continue
        if rate > 0:
            edges.append({"client": client, "server": server, "rate": rate})

    if not edges:
        return {"source": "tempo/service-graph", "available": False,
                "reason": f"{len(result)} series returned but no usable "
                          f"caller/callee edge among them",
                "edges": []}

    return {"source": "tempo/service-graph", "available": True,
            "window_end": _iso(end), "edges": edges}


# ── pipeline ingest rates ────────────────────────────────────────────────────

# Rates describing the observability pipeline's own throughput, as opposed to
# the application's. The paper states these as evidence that collection was
# sustained for the duration of a trial, so they are measured per trial over the
# baseline window and aggregated by score.py -- not quoted from a config file.
# Each is read from the component's own self-instrumentation.
INGEST_QUERIES = {
    # Samples ingested per scrape, averaged across scrape targets.
    "prometheus_samples_per_scrape": "avg(scrape_samples_scraped)",
    # Loki entries per minute across all streams.
    "loki_entries_per_minute": "sum(rate(loki_distributor_lines_received_total[5m])) * 60",
    # Tempo spans per second at whatever sampling rate is in force.
    "tempo_spans_per_second": "sum(rate(tempo_distributor_spans_received_total[5m]))",
}

# Achieved application request rate. This is an outcome of the 50-virtual-user
# workload, not a setting: k6 controls concurrency, and the rate is whatever the
# system managed. Reporting the concurrency as though it were a rate is an error
# the paper's own notes flag.
#
# Which label scopes the series to the platform depends on how Prometheus was
# configured to scrape it, and getting that wrong fails silently -- the query
# parses, matches nothing, and the quantity never appears. Checked against a live
# cluster: under kube-prometheus-stack's ServiceMonitors the series carry
# `namespace`, but under a static scrape config they carry only `app`/`job`, and
# the namespace form returns zero series. So the candidates are tried in order
# and the one that matched is recorded.
#
# There is deliberately no unscoped fallback. A `sum(rate(...))` over every
# series Prometheus can see would return a number under almost any configuration,
# and it would be the request rate of whatever else shares the cluster.
REQUEST_RATE_QUERIES = [
    ("namespace", 'sum(rate(http_server_requests_seconds_count{{namespace="{ns}"}}[5m]))'),
    ("app", 'sum(rate(http_server_requests_seconds_count{{app=~"{svcs}"}}[5m]))'),
    ("job", 'sum(rate(http_server_requests_seconds_count{{job=~"{svcs}"}}[5m]))'),
]


def collect_pipeline_rates(prometheus: str, namespace: str,
                           services: Iterable[str], start: float,
                           end: float, step: int) -> dict[str, Any]:
    """Ingest and load rates over [start, end]. Unavailable stays None."""
    out: dict[str, Any] = {"source": "prometheus", "rates": {},
                           "unavailable": [], "queries_used": {}}

    def record(name: str, series: list[tuple[float, float]] | None,
               promql: str, scope: str | None = None) -> bool:
        if not series:
            return False
        values = [v for _, v in series]
        out["rates"][name] = {
            "mean": sum(values) / len(values),
            "min": min(values),
            "max": max(values),
            "n_samples": len(values),
        }
        out["queries_used"][name] = {"promql": promql, "scope": scope}
        return True

    for name, promql in INGEST_QUERIES.items():
        if not record(name, query_range(prometheus, promql, start, end, step),
                      promql):
            out["rates"][name] = None
            out["unavailable"].append(name)

    svcs = "|".join(services)
    for scope, template in REQUEST_RATE_QUERIES:
        promql = template.format(ns=namespace, svcs=svcs)
        if record("requests_per_second",
                  query_range(prometheus, promql, start, end, step),
                  promql, scope):
            break
    else:
        out["rates"]["requests_per_second"] = None
        out["unavailable"].append("requests_per_second")

    return out


def _incident_epoch(inc: dict[str, Any]) -> float | None:
    # `executedAt` is last but it is not optional: it is the *only* timestamp on
    # alerting-service's RemediationRecord, so without it every remediation
    # timestamps as None, falls outside the trial window, and
    # detection_to_action_s returns None for every trial -- after a campaign has
    # already run. The incident keys stay ahead of it so incident behaviour is
    # unchanged; no record carries both.
    for key in ("detectedAt", "timestamp", "createdAt", "occurredAt", "executedAt"):
        val = inc.get(key)
        if val is None:
            continue
        if isinstance(val, (int, float)):
            # Heuristic on magnitude: milliseconds vs seconds.
            return float(val) / 1000.0 if val > 1e11 else float(val)
        try:
            return datetime.fromisoformat(str(val).replace("Z", "+00:00")).timestamp()
        except ValueError:
            continue
    return None


# ── window assembly ──────────────────────────────────────────────────────────

def collect_window(cfg: dict[str, Any], start: float, end: float) -> dict[str, Any]:
    """Collect all pillars plus detections for [start, end]."""
    ep = cfg["endpoints"]
    ns = cfg["namespaces"]["aml"]
    services = cfg["services"]
    step = cfg["experiment"]["cycle_seconds"]

    return {
        "window": {"start": start, "end": end,
                   "start_iso": _iso(start), "end_iso": _iso(end),
                   "step_seconds": step},
        "metrics": collect_metrics(ep["prometheus"], ns, services, start, end, step),
        "logs": collect_logs(ep["loki"], ns, services, start, end, step),
        "traces": collect_traces(ep["tempo"], services, start, end, step),
        "detections": collect_detections(ep["alerting"], start, end),
        "remediations": collect_remediations(ep["alerting"], start, end),
        "pipeline_rates": collect_pipeline_rates(ep["prometheus"], ns, services,
                                                 start, end, step),
        "service_graph": collect_service_graph(ep["prometheus"], start, end),
    }


def preflight(cfg: dict[str, Any]) -> dict[str, bool]:
    """Check every endpoint answers before burning an experiment run."""
    ep = cfg["endpoints"]
    checks = {
        "prometheus": f"{ep['prometheus']}/-/healthy",
        "loki": f"{ep['loki']}/ready",
        "tempo": f"{ep['tempo']}/ready",
        "alerting": f"{ep['alerting']}/api/v1/incidents?limit=1",
    }
    results = {}
    for name, url in checks.items():
        try:
            results[name] = requests.get(url, timeout=10).status_code < 400
        except requests.RequestException:
            results[name] = False
    return results
