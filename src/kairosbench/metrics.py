"""Trace-derived metrics.

Definitions deliberately mirror the sample paper (Gan et al., ASPLOS'19) so
that KairosBench numbers can be placed alongside the 2019 characterisation
without re-deriving anything. Where we depart, it is noted.
"""

from __future__ import annotations

from typing import Any

from .schema import TraceMetrics

# OTel span kinds as they appear in Tempo's JSON.
_CLIENT = {"SPAN_KIND_CLIENT", "client"}
_SERVER = {"SPAN_KIND_SERVER", "server"}
_PRODUCER = {"SPAN_KIND_PRODUCER", "producer"}


def _spans(trace: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten Tempo's batch/scope nesting into a list of spans."""
    out: list[dict[str, Any]] = []
    for batch in trace.get("batches", []):
        resource = {
            a["key"]: a["value"].get("stringValue")
            for a in batch.get("resource", {}).get("attributes", [])
        }
        for scope in batch.get("scopeSpans", []):
            for span in scope.get("spans", []):
                span["_service"] = resource.get("service.name", "unknown")
                out.append(span)
    return out


def _duration_ms(span: dict[str, Any]) -> float:
    start = int(span.get("startTimeUnixNano", 0))
    end = int(span.get("endTimeUnixNano", 0))
    return (end - start) / 1e6


def _depth(spans: list[dict[str, Any]]) -> int:
    """Longest parent -> child chain."""
    by_id = {s.get("spanId"): s for s in spans}
    memo: dict[str, int] = {}

    def walk(span_id: str, seen: frozenset[str]) -> int:
        if span_id in memo:
            return memo[span_id]
        span = by_id.get(span_id)
        if span is None:
            return 0
        parent = span.get("parentSpanId")
        # Guard against malformed traces with cycles rather than recursing forever.
        if not parent or parent not in by_id or parent in seen:
            memo[span_id] = 1
        else:
            memo[span_id] = 1 + walk(parent, seen | {span_id})
        return memo[span_id]

    return max((walk(s["spanId"], frozenset()) for s in spans if s.get("spanId")), default=0)


def from_trace(
    trace: dict[str, Any], request_class: str = "unknown", ai_class: str = "A0"
) -> TraceMetrics:
    """Compute TraceMetrics for one complete trace."""
    spans = _spans(trace)
    if not spans:
        raise ValueError("trace contains no spans")

    root = next((s for s in spans if not s.get("parentSpanId")), spans[0])
    services = {s["_service"] for s in spans}

    client_spans = [s for s in spans if s.get("kind") in _CLIENT | _PRODUCER]
    server_spans = {s.get("parentSpanId"): s for s in spans if s.get("kind") in _SERVER}

    # Network time = the gap a caller waits that the callee did not spend
    # working: (client span duration - matching server span duration). This is
    # the same decomposition the sample paper uses for its Figure 15, and it is
    # the quantity RQ1 predicts will collapse for A2/A3 request classes -- a
    # single inference span swamps every RPC gap in the trace.
    network_ms = 0.0
    unmatched = 0
    for cs in client_spans:
        ss = server_spans.get(cs.get("spanId"))
        if ss is not None:
            network_ms += max(0.0, _duration_ms(cs) - _duration_ms(ss))
        else:
            unmatched += 1
            # No matching server span: the callee is uninstrumented (a database,
            # a broker, an external LLM endpoint). Attributing the whole span to
            # network would badly overstate it -- an LLM call is almost entirely
            # callee-side compute. Count it as application time and record the
            # gap; see docs/design-space.md "Uninstrumented callees".
            pass

    critical_path_ms = _duration_ms(root)

    return TraceMetrics(
        trace_id=trace.get("traceID", root.get("traceId", "")),
        service_hops=len(services),
        trace_depth=_depth(spans),
        span_count=len(spans),
        client_span_count=len(client_spans),
        critical_path_ms=critical_path_ms,
        network_ms=network_ms,
        application_ms=max(0.0, critical_path_ms - network_ms),
        unmatched_client_spans=unmatched,
        request_class=request_class,
        ai_class=ai_class,  # type: ignore[arg-type]
    )


def telemetry_cost(trace: dict[str, Any]) -> tuple[int, int]:
    """RQ4: (span_count, approximate serialised bytes) for one trace.

    Bytes are measured on the JSON representation, which overstates OTLP's
    protobuf encoding. Report it as a RATIO between request classes, never as
    an absolute -- the ratio is what the RQ4 claim rests on and it is robust to
    the encoding difference.
    """
    import json

    return len(_spans(trace)), len(json.dumps(trace).encode("utf-8"))
