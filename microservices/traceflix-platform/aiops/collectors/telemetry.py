"""
Telemetry collectors for the real TraceFlix stack.

Two interchangeable backends return an identical `Window` schema so the ML
pipeline is agnostic to source:

  * LIVE  (TF_LIVE=1): issues PromQL / LogQL / TraceQL against the deployed
    Prometheus, Loki and Tempo. Metric names are those produced by the
    OpenTelemetry Java agent v2.12.0 and surfaced through the collector's
    Prometheus exporter (dots become underscores, units suffixed), e.g.:
        http.server.request.duration  -> http_server_request_duration_seconds_*
        jvm.memory.used               -> jvm_memory_used_bytes
        jvm.cpu.recent_utilization    -> jvm_cpu_recent_utilization_ratio
    Because OTEL_METRICS_EXPORTER=otlp, these arrive via OTLP -> collector ->
    Prometheus exporter, so the `job="otel-collector"` series carry a
    `service_name` label (resource_to_telemetry_conversion is enabled).

  * SYNTHETIC (default): statistically plausible signals with modest, overlapping
    fault shifts -- lets the full C1-C4 analysis run with no cluster.

Run live once a port-forward (or in-cluster DNS) is available:
    TF_LIVE=1 PROM_URL=http://localhost:9090 LOKI_URL=... TEMPO_URL=... \
      python -m ml.experiments.run_experiment
"""
from __future__ import annotations

import os
import random
import threading
from dataclasses import dataclass, field

import numpy as np

from ml.configs import LOKI_URL, PROM_URL, TEMPO_URL, VM_URL

LIVE = os.getenv("TF_LIVE", "0") == "1"


@dataclass
class Window:
    ts: float
    service: str
    fault: str                       # ground-truth label
    metrics: dict = field(default_factory=dict)
    logs: dict = field(default_factory=dict)
    traces: dict = field(default_factory=dict)
    events: dict = field(default_factory=dict)


# ===========================================================================
# LIVE collectors
# ===========================================================================
_HTTP = None
_HTTP_LOCK = threading.Lock()


def _http():
    """One pooled client for every live query, shared across threads.

    ``httpx.get`` builds a throwaway client per call, and building one costs about
    100 ms of CPU (it loads an SSL context even for plain http). An instant makes
    ~135 queries over nine threads, all holding the GIL for that construction, so
    in the pod 81 Prometheus queries took 7 s per-call against 0.3 s on a shared
    client: collection, not the models, was what set the page's ~20 s cadence.
    Timeouts are passed per request, so the values each call used are unchanged.
    """
    global _HTTP
    with _HTTP_LOCK:
        if _HTTP is None:
            import httpx
            _HTTP = httpx.Client(limits=httpx.Limits(max_connections=64,
                                                     max_keepalive_connections=32))
    return _HTTP


def _prom_instant(query: str, base: str = PROM_URL,
                  at: float | None = None) -> float:
    """Instant PromQL. ``at`` evaluates the query at a past instant instead of
    now, which is what lets a recorded fault-injection campaign be reconstructed
    after the fact: without it every window of a past episode would be filled
    with present-moment telemetry and silently mislabelled."""
    try:
        params = {"query": query}
        if at is not None:
            params["time"] = f"{at:.3f}"
        r = _http().get(f"{base}/api/v1/query", params=params, timeout=10)
        res = r.json().get("data", {}).get("result", [])
        v = float(res[0]["value"][1]) if res else 0.0
        # A quantile over a bucket rate of zero is NaN, and Prometheus returns it
        # as the literal "NaN" -- a successful parse, so the except below never
        # sees it. It reaches the feature matrix, where GradientBoosting refuses
        # it outright and the tree models silently treat it as a category of its
        # own. It means the service served no requests in the window, which is
        # the same fact as the empty result already mapped to 0.0 above, so it
        # maps there too. Insidious rather than merely noisy if left in: a
        # starved service is exactly the one under fault, so the NaN correlates
        # with the label and flatters whatever model tolerates it.
        return 0.0 if v != v else v
    except Exception:
        return 0.0


def collect_metrics_live(service: str, at: float | None = None) -> dict:
    """PromQL over OTel-agent metrics. `service_name` is the resource label the
    Prometheus exporter emits when resource_to_telemetry_conversion is on."""
    s = f'service_name="{service}"'
    w = "2m"
    # NB: every query below must carry `at`. A partially time-parameterised
    # window would mix past and present telemetry in one feature vector, which
    # no downstream check would catch.
    return {
        # request throughput / errors from the HTTP server histogram count
        "req_rate": _prom_instant(
            f"sum(rate(http_server_request_duration_seconds_count{{{s}}}[{w}]))",
            at=at),
        "err_rate": _prom_instant(
            f'sum(rate(http_server_request_duration_seconds_count{{{s},'
            f'http_response_status_code=~"5.."}}[{w}]))',
            at=at),
        "p50_latency": _prom_instant(
            f"histogram_quantile(0.5, sum(rate("
            f"http_server_request_duration_seconds_bucket{{{s}}}[{w}])) by (le))",
            at=at),
        "p99_latency": _prom_instant(
            f"histogram_quantile(0.99, sum(rate("
            f"http_server_request_duration_seconds_bucket{{{s}}}[{w}])) by (le))",
            at=at),
        # JVM metrics from the agent
        "cpu": _prom_instant(f"avg(jvm_cpu_recent_utilization_ratio{{{s}}})", at=at),
        "mem": _prom_instant(f"sum(jvm_memory_used_bytes{{{s}}})", at=at),
        "gc_pause": _prom_instant(
            f"sum(rate(jvm_gc_duration_seconds_sum{{{s}}}[{w}]))", at=at),
        "threads": _prom_instant(f"avg(jvm_thread_count{{{s}}})", at=at),
        # historical baseline (C4): mem over a long window from VictoriaMetrics
        "mem_baseline_1h": _prom_instant(
            f"avg_over_time(jvm_memory_used_bytes{{{s}}}[1h])", base=VM_URL, at=at),
    }


def collect_logs_live(service: str) -> dict:
    def count(expr: str) -> float:
        try:
            r = _http().get(
                f"{LOKI_URL}/loki/api/v1/query",
                params={"query": f"sum(count_over_time({expr}[2m]))"},
                timeout=10,
            )
            res = r.json().get("data", {}).get("result", [])
            return float(res[0]["value"][1]) if res else 0.0
        except Exception:
            return 0.0

    base = f'{{service_name="{service}"}}'
    return {
        "log_volume": count(base),
        "error_logs": count(base + ' |~ "(?i)error|exception"'),
        "warn_logs": count(base + ' |~ "(?i)warn"'),
        # the controllers log "received headers" per request -> request proxy
        "request_logs": count(base + ' |= "received headers"'),
    }


_TRACE_WINDOW = 300.0      # seconds of trace history a window summarises
_TRACE_LIMIT = 5000        # high enough that a busy service is counted, not capped


def _tempo_search(query: str, lo: float, hi: float) -> list:
    """Traces matching `query` in [lo, hi], as a list of trace summaries.

    Two parameters here are load-bearing and were both wrong before.

    ``limit`` caps the response, and the cap is silent: at the previous value of
    200 every service returned exactly 200 traces in every window, so
    `trace_count` was the limit rather than a measurement and carried no
    information at all. It is now well above the busiest observed window.

    ``start``/``end`` bound the search, in Unix *seconds*. Without them Tempo
    searches its whole retention, so a window's "trace count" was a running total
    over hours rather than a count for that moment. Note the lag: a trace is not
    immediately searchable by time range, so a window shorter than a couple of
    minutes returns nothing even under load -- which is why the window is 300 s
    rather than the 120 s used by the metric rates.
    """
    r = _http().get(
        f"{TEMPO_URL}/api/search",
        params={"q": query, "limit": _TRACE_LIMIT,
                "start": int(lo), "end": int(hi)},
        timeout=30,
    )
    return r.json().get("traces") or []


def collect_traces_live(service: str, at: float | None = None) -> dict:
    """TraceQL via Tempo search API.

    ``error_spans`` counts traces containing a span whose status is error for
    this service. The previous implementation looked for a ``rootTraceName``
    beginning with "error", or an ``error`` key on the trace summary; Tempo's
    search response carries neither, so the count was structurally zero on every
    window and the trace pillar's error signal never existed. ``status = error``
    is the TraceQL predicate that actually discriminates -- on the deployed mesh
    it separates services erroring at ~10% of traces from those at none.
    """
    hi = at if at is not None else __import__("time").time()
    lo = hi - _TRACE_WINDOW
    sel = f'resource.service.name = "{service}"'
    try:
        traces = _tempo_search(f"{{ {sel} }}", lo, hi)
        durs = [t.get("durationMs", 0) for t in traces]
        try:
            errs = len(_tempo_search(f"{{ {sel} && status = error }}", lo, hi))
        except Exception:
            errs = 0
        return {
            "trace_count": float(len(traces)),
            "mean_span_ms": float(np.mean(durs)) if durs else 0.0,
            "p99_span_ms": float(np.percentile(durs, 99)) if durs else 0.0,
            "error_spans": float(errs),
        }
    except Exception:
        return {"trace_count": 0.0, "mean_span_ms": 0.0,
                "p99_span_ms": 0.0, "error_spans": 0.0}


_EVENT_WINDOW = 120.0      # seconds of event history a window summarises


def _event_age(e, now: float) -> float:
    """Seconds since this event last occurred, or +inf if it carries no time.

    `last_timestamp` is unset on events emitted through the newer events API, so
    `event_time` is consulted as well; an event datable by neither is treated as
    infinitely old and therefore excluded, which is the conservative direction.
    """
    for attr in ("last_timestamp", "event_time", "first_timestamp"):
        ts = getattr(e, attr, None)
        if ts is not None:
            try:
                return now - ts.timestamp()
            except Exception:
                continue
    return float("inf")


def collect_events_live(service: str, at: float | None = None) -> dict:
    """K8s events (OOMKilled / CrashLoopBackOff / restarts) via the API server.

    Bounded to the last ``_EVENT_WINDOW`` seconds, which the unbounded version was
    not, and the difference is not cosmetic. Kubernetes retains events for about
    an hour, so counting all of them gave a window the events of every episode in
    the preceding hour: a pod_kill's BackOff events stayed in the feature vector
    long after the fault had been cleared and the windows relabelled normal, so
    the negative class carried the positive class's signature. Worse for this
    campaign, staging an operating point scales deployments, and the resulting
    pod churn would then have appeared in every window of the regime -- putting
    regime-correlated signal into the one pillar that distinguishes C4 from C3.

    Counts use each event's own ``count`` field, since Kubernetes coalesces a
    repeated event into one object with a running total rather than emitting it
    again.

    Requires in-cluster RBAC or a kubeconfig; degrades to zeros otherwise.
    """
    now = at if at is not None else __import__("time").time()
    try:
        from kubernetes import client, config  # type: ignore

        try:
            config.load_incluster_config()
        except Exception:
            config.load_kube_config()
        v1 = client.CoreV1Api()
        from ml.configs import NAMESPACE

        evs = v1.list_namespaced_event(NAMESPACE).items
        rel = [e for e in evs
               if service in (e.involved_object.name or "")
               and _event_age(e, now) <= _EVENT_WINDOW]

        def n(pred) -> float:
            return float(sum(int(getattr(e, "count", 1) or 1)
                             for e in rel if pred(e)))

        return {
            # both spellings: the node-level event is OOMKilling, the container
            # status reason OOMKilled, and which surfaces depends on the runtime
            "oomkilled": n(lambda e: "OOMKill" in (e.reason or "")),
            "crashloop": n(lambda e: "CrashLoop" in (e.reason or "")),
            "pod_restarts": n(lambda e: (e.reason or "") in ("BackOff", "Killing")),
            "unhealthy": n(lambda e: (e.reason or "") == "Unhealthy"),
        }
    except Exception:
        return {"oomkilled": 0.0, "crashloop": 0.0,
                "pod_restarts": 0.0, "unhealthy": 0.0}


# ===========================================================================
# SYNTHETIC collectors (offline) -- same schema, fault-dependent shifts
# ===========================================================================
_FAULT_SHIFT = {
    "normal": {},
    "cpu_saturation": {"cpu": 2.4, "p99_latency": 1.6, "threads": 1.4, "gc_pause": 1.5},
    "memory_leak": {"mem": 2.0, "gc_pause": 2.2, "err_rate": 1.2},
    "latency_spike": {"p50_latency": 2.0, "p99_latency": 2.3, "threads": 1.5},
    "pod_kill": {"err_rate": 2.4, "req_rate": 0.5, "restart": 1.0},
    "network_partition": {"err_rate": 2.2, "req_rate": 0.5, "request_logs": 0.5},
    # A caller whose dependency is failing: it returns errors of its own while it
    # waits on and retries the failing callee. Used only by the *propagating*
    # generator (ml.dataset.generate_rca_run); never drawn as an injected fault,
    # so it is absent from FAULT_TYPES and cannot appear in the detection runs.
    "downstream_errors": {"err_rate": 1.8, "p50_latency": 1.9, "p99_latency": 2.2,
                          "threads": 1.5},
    # An unrelated background incident: a service erroring on its own account,
    # off the injected fault's call path. Real meshes are never quiet, and this
    # is the confounder that a "root of the error tree" rule must survive --
    # it presents a second, spurious root. Localisation experiment only.
    "background_errors": {"err_rate": 1.6, "p99_latency": 1.3},
}


def _synth(service: str, fault: str, ts: float, rng: random.Random,
           is_origin: bool = True, err_span_level: float | None = None) -> Window:
    sh = _FAULT_SHIFT.get(fault, {})
    g = lambda base, key, noise=0.35: max(
        0.0, base * sh.get(key, 1.0) * (1 + rng.gauss(0, noise))
    )
    metrics = {
        "req_rate": g(20, "req_rate"),
        "err_rate": g(0.3, "err_rate"),
        "p50_latency": g(0.03, "p50_latency"),
        "p99_latency": g(0.15, "p99_latency"),
        "cpu": g(0.25, "cpu"),
        "mem": g(180e6, "mem"),
        "gc_pause": g(0.05, "gc_pause"),
        "threads": g(30, "threads"),
        "mem_baseline_1h": 180e6,  # stable baseline; leak deviates from it
    }
    logs = {
        "log_volume": g(120, "req_rate"),
        "error_logs": g(1.0, "err_rate", 0.5),
        "warn_logs": g(2.0, "warn_logs", 0.5),
        "request_logs": g(20, "req_rate"),
    }
    traces = {
        "trace_count": g(20, "req_rate"),
        "mean_span_ms": g(30, "p50_latency") * 1000,
        "p99_span_ms": g(150, "p99_latency") * 1000,
    }
    # NB: error_spans MUST be drawn after the three fields above. `g` consumes
    # the rng, so reordering these draws silently changes every trace-bearing
    # window and moves the C3/C4 detection results.
    if err_span_level is None:
        # BASE generator (detection: RQ1/RQ3/RQ4). Error spans are
        # origin-conditional, which makes the origin the *unique* emitter.
        # This is why the base generator cannot support a localisation
        # experiment: the feature is then a rescaling of the ground-truth
        # origin flag. See generate_rca_run for the propagating variant.
        traces["error_spans"] = (g(5.0, "err_rate", 0.3)
                                 if (fault != "normal" and is_origin)
                                 else g(0.2, "err_rate", 0.4))
    else:
        # PROPAGATING generator (localisation: RQ2). Error spans are produced by
        # the fault travelling up the call path and attenuating as it goes; the
        # level is supplied by the caller from *hop distance*, and `is_origin` is
        # not consulted at all. Every service on the error path therefore emits
        # spans, and the origin is distinguished only by sitting at the root of
        # the error tree -- which a localiser must recover from the call graph.
        traces["error_spans"] = g(0.2 + 4.8 * err_span_level, "err_rate", 0.45)
    events = {
        "oomkilled": 1.0 if (fault == "memory_leak" and rng.random() < 0.3) else 0.0,
        "crashloop": 1.0 if fault == "pod_kill" else 0.0,
        "pod_restarts": 1.0 if sh.get("restart") else 0.0,
        "unhealthy": 1.0 if fault in {"memory_leak", "pod_kill"} else 0.0,
    }
    return Window(ts, service, fault, metrics, logs, traces, events)


def collect_window(service: str, fault: str, ts: float, rng: random.Random,
                   is_origin: bool = True,
                   err_span_level: float | None = None) -> Window:
    if LIVE:
        # `ts` is the instant this window represents. Metrics and traces are both
        # reconstructed at it -- Tempo's search takes a start/end bound, so the
        # trace pillar is time-parameterised too. Logs and events are not, so a
        # *historical* replay still carries present-moment values for those two
        # and C2/C4 remain invalid for a past campaign; a live campaign, where
        # `ts` is now, is unaffected.
        return Window(
            ts, service, fault,
            metrics=collect_metrics_live(service, at=ts),
            logs=collect_logs_live(service),
            traces=collect_traces_live(service, at=ts),
            events=collect_events_live(service, at=ts),
        )
    return _synth(service, fault, ts, rng, is_origin, err_span_level)
