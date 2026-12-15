"""Canonical result schema.

Every application in the suite produces results in exactly this shape,
regardless of language, framework or domain. That uniformity is what makes
cross-application comparison possible, and it is bought entirely by
OpenTelemetry semantic conventions -- not by any shared application code.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Any, Literal

Regime = Literal["interactive", "transactional", "regulatory", "streaming", "mixed"]
AIClass = Literal["A0", "A1", "A2", "A3", "A4"]


@dataclass(frozen=True)
class TraceMetrics:
    """Metrics derived from a single trace.

    Definitions follow the sample paper so the numbers are directly
    comparable with the 2019 characterisation.
    """

    trace_id: str
    service_hops: int          # unique resource.service.name values
    trace_depth: int           # longest parent -> child chain
    span_count: int
    client_span_count: int     # SPAN_KIND_CLIENT -- the RPC count
    critical_path_ms: float    # root span duration
    # RQ1: the computation:communication split. `network_ms` is the sum of
    # (client span duration - matching server span duration) across the trace.
    network_ms: float
    application_ms: float
    request_class: str
    ai_class: AIClass
    # Client spans with no matching server span. The network split is computed
    # by subtracting a server span from its caller's client span, so where the
    # callee is uninstrumented -- a database, a broker, a model endpoint --
    # there is nothing to subtract. This count is what bounds confidence in
    # the network column, and it is reported beside it rather than folded in.
    unmatched_client_spans: int = 0

    @property
    def network_fraction(self) -> float:
        """Share of critical path spent in network processing.

        The sample paper reports up to 36% for its social network service.
        RQ1 asks whether that survives an LLM tier -- expect it to collapse
        for A2/A3 classes, where a single inference span dominates.
        """
        total = self.network_ms + self.application_ms
        return self.network_ms / total if total > 0 else 0.0


@dataclass(frozen=True)
class SLIReading:
    """One SLI evaluated over one observation window."""

    sli_id: str
    family: str                # latency | error | deadline | completeness |
                               # correctness | freshness | quality | compliance
    value: float
    unit: str
    breached: bool             # did it violate its objective in this window?
    objective: dict[str, Any] | None


@dataclass
class Window:
    """One observation window for one application.

    Deliberately identical in shape across every backend and every app: the
    harness can be pointed at any OTel-instrumented system and fill this in.
    """

    app_id: str
    regime: Regime
    start: datetime
    end: datetime
    fault_id: str | None       # None during baseline/recovery phases
    phase: Literal["warmup", "steady", "fault", "recovery"]
    repetition: int
    slis: list[SLIReading] = field(default_factory=list)
    traces: list[TraceMetrics] = field(default_factory=list)
    telemetry_bytes: int = 0   # RQ4: cost of visibility
    span_count: int = 0        # RQ4: cardinality

    def breached_families(self) -> set[str]:
        """Which SLI families detected a problem in this window.

        This set, cross-tabulated against (regime, fault), IS the RQ2 result.
        """
        return {s.family for s in self.slis if s.breached}


@dataclass
class RunResult:
    """A complete run: one app, one fault, all phases, all repetitions."""

    app_id: str
    regime: Regime
    fault_id: str
    started: datetime
    windows: list[Window] = field(default_factory=list)
    # Provenance -- without these the run is not reproducible and must not be
    # published. `kb verify` refuses to record a run with any of them empty.
    app_sha: str = ""
    harness_sha: str = ""
    environment: dict[str, Any] = field(default_factory=dict)
    live_mode_asserted: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
