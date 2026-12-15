#!/usr/bin/env python3
"""
RQ2 in miniature: a fault that latency SLIs cannot see.

WHAT THIS DEMONSTRATES
----------------------
Case Management is stopped while Transaction Monitoring keeps accepting
traffic. Every transaction is still evaluated, every alert is still raised,
every HTTP request still returns 200 in single-digit milliseconds. Latency and
error-rate SLIs stay flat and green throughout.

Meanwhile no Case is ever opened, so every obligation raised during the outage
passes its deadline undischarged. `aml_obligations_overdue` climbs and
`aml_obligations_deadline_missed_total` increments.

Same fault. One family of SLIs sees nothing; another sees it immediately. That
divergence is the RQ2 claim, and this script produces it as a CSV and a summary
table rather than as an assertion.

PHASES
------
  baseline   everything healthy      -> obligations open and discharge
  fault      case-management stopped -> obligations open, never discharge
  recovery   case-management back    -> backlog drains as LATE discharges

USAGE
-----
  python scripts/rq2_obligation_demo.py                  # full run, ~5 minutes
  python scripts/rq2_obligation_demo.py --no-infra       # against running infra
  python scripts/rq2_obligation_demo.py --baseline 30 --fault 90 --recovery 60

Stdlib only, so it runs in any interpreter without installing anything.
matplotlib is used if present and skipped if not.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
COMPOSE = [
    "docker", "compose",
    "-f", str(REPO / "infrastructure" / "docker-compose.yml"),
    "-f", str(REPO / "infrastructure" / "docker-compose.rq2.yml"),
]

TM = "http://localhost:8081"
CM = "http://localhost:8080"

# A transaction that trips the high-value and corridor rules, so every request
# raises an alert and therefore opens exactly one obligation. Keeping the
# alert:transaction ratio at 1:1 means obligation counts are directly readable
# off the request count with no inference.
ALERTING_TX = {
    "customerId": "cust-rq2",
    "amount": "15000",
    "currency": "GBP",
    "originCountry": "GB",
    "destinationCountry": "IR",
    "channel": "SWIFT",
}

# -- metrics we pull off /actuator/prometheus --------------------------------
COUNTERS = [
    "aml_obligations_opened_total",
    "aml_obligations_discharged_total",
    "aml_obligations_discharged_late_total",
    "aml_obligations_deadline_missed_total",
]
GAUGES = [
    "aml_obligations_outstanding",
    "aml_obligations_overdue",
]


# -----------------------------------------------------------------------------
# Prometheus text-exposition parsing
# -----------------------------------------------------------------------------

_SAMPLE = re.compile(r"^(?P<name>[a-zA-Z_:][\w:]*)(?:\{(?P<labels>[^}]*)\})?\s+(?P<value>.+)$")


def parse_exposition(text: str) -> list[tuple[str, dict[str, str], float]]:
    """(name, labels, value) for every sample. Comments and NaNs dropped."""
    out: list[tuple[str, dict[str, str], float]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = _SAMPLE.match(line)
        if not m:
            continue
        try:
            value = float(m.group("value").split()[0])
        except ValueError:
            continue
        if value != value:  # NaN -- Micrometer emits these for empty quantiles
            continue
        labels: dict[str, str] = {}
        if raw := m.group("labels"):
            for pair in re.findall(r'(\w+)="((?:[^"\\]|\\.)*)"', raw):
                labels[pair[0]] = pair[1]
        out.append((m.group("name"), labels, value))
    return out


def scrape(base_url: str, timeout: float = 5.0) -> list[tuple[str, dict, float]]:
    with urllib.request.urlopen(f"{base_url}/actuator/prometheus", timeout=timeout) as r:
        return parse_exposition(r.read().decode("utf-8", errors="replace"))


def total(samples, name: str) -> float:
    """Sum a metric across all label combinations."""
    return sum(v for n, _, v in samples if n == name)


def evaluate_buckets(samples) -> tuple[dict[float, float], float]:
    """Cumulative histogram buckets and request count for the evaluate endpoint."""
    buckets: dict[float, float] = {}
    total = 0.0
    for n, labels, v in samples:
        if "evaluate" not in labels.get("uri", ""):
            continue
        if n == "http_server_requests_seconds_bucket":
            le = labels.get("le", "")
            try:
                buckets[float(le)] = v
            except ValueError:
                if le == "+Inf":
                    buckets[float("inf")] = v
        elif n == "http_server_requests_seconds_count":
            total += v
    return buckets, total


def _quantile_from_buckets(buckets: dict[float, float], total: float,
                           q: float = 0.99) -> float:
    """Linear interpolation within the containing bucket, in milliseconds.

    The same computation Prometheus' histogram_quantile performs.
    """
    if not buckets or total <= 0:
        return float("nan")
    ordered = sorted(buckets.items())
    rank = q * total
    prev_le, prev_count = 0.0, 0.0
    for le, count in ordered:
        if count >= rank:
            if le == float("inf"):
                return prev_le * 1000.0
            span = count - prev_count
            frac = (rank - prev_count) / span if span > 0 else 0.0
            return (prev_le + (le - prev_le) * frac) * 1000.0
        prev_le, prev_count = le, count
    return prev_le * 1000.0


def evaluate_p99_lifetime(samples) -> float:
    """Percentile over all requests since process start.

    Retained for contrast only. It is damped by history and must not be used to
    judge whether latency changed during an injection window.
    """
    buckets, total = evaluate_buckets(samples)
    return _quantile_from_buckets(buckets, total)


def evaluate_p99_window(prev: tuple[dict[float, float], float] | None,
                        cur: tuple[dict[float, float], float]) -> float:
    """Percentile over the requests served between two scrapes.

    This is the figure the verdict uses: it is undamped by history, so a rise
    during injection is visible if one occurs.
    """
    cur_b, cur_t = cur
    if prev is None:
        return float("nan")
    prev_b, prev_t = prev
    delta_total = cur_t - prev_t
    if delta_total <= 0:
        return float("nan")
    delta_b = {le: cur_b.get(le, 0.0) - prev_b.get(le, 0.0) for le in cur_b}
    return _quantile_from_buckets(delta_b, delta_total)


def http_counts(samples) -> tuple[float, float]:
    """(total requests, 5xx requests) on the evaluate endpoint."""
    tot = err = 0.0
    for n, labels, v in samples:
        if n != "http_server_requests_seconds_count":
            continue
        if "evaluate" not in labels.get("uri", ""):
            continue
        tot += v
        if labels.get("status", "").startswith("5") or labels.get("outcome") == "SERVER_ERROR":
            err += v
    return tot, err


# -----------------------------------------------------------------------------
# Load
# -----------------------------------------------------------------------------

def post_transaction(timeout: float = 5.0) -> tuple[bool, float]:
    """Fire one alert-raising transaction. Returns (ok, client-observed ms)."""
    body = json.dumps(ALERTING_TX).encode()
    req = urllib.request.Request(
        f"{TM}/api/v1/transactions/evaluate",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read()
            return True, (time.perf_counter() - t0) * 1000.0
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError):
        return False, (time.perf_counter() - t0) * 1000.0


def wait_healthy(base_url: str, label: str, timeout_s: float = 180.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/actuator/health", timeout=3) as r:
                if json.loads(r.read()).get("status") == "UP":
                    print(f"  {label} is UP")
                    return True
        except Exception:
            pass
        time.sleep(2)
    print(f"  !! {label} did not become healthy within {timeout_s:.0f}s", file=sys.stderr)
    return False


# -----------------------------------------------------------------------------
# Sampling
# -----------------------------------------------------------------------------

@dataclass
class Sample:
    t: float
    phase: str
    timestamp: str
    obligations_opened: float = 0.0
    obligations_discharged: float = 0.0
    obligations_discharged_late: float = 0.0
    obligations_deadline_missed: float = 0.0
    obligations_outstanding: float = 0.0
    obligations_overdue: float = 0.0
    http_p99_ms: float = float("nan")          # windowed -- used for the verdict
    http_p99_lifetime_ms: float = float("nan")  # cumulative -- contrast only
    http_requests: float = 0.0
    http_5xx: float = 0.0
    client_ok: int = 0
    client_failed: int = 0
    client_p_max_ms: float = 0.0


@dataclass
class Phase:
    name: str
    seconds: float
    before: str | None = None      # docker compose action to run first
    samples: list[Sample] = field(default_factory=list)


# Previous scrape's buckets, so each tick can compute a windowed percentile.
# Module-level rather than threaded through the call chain: this is a
# single-threaded measurement script and the alternative obscured the flow.
_PREV_BUCKETS: tuple[dict[float, float], float] | None = None


def take_sample(t0: float, phase: str, client: tuple[int, int, float]) -> Sample:
    global _PREV_BUCKETS
    s = scrape(TM)
    reqs, errs = http_counts(s)
    ok, failed, pmax = client
    cur = evaluate_buckets(s)
    windowed = evaluate_p99_window(_PREV_BUCKETS, cur)
    _PREV_BUCKETS = cur
    return Sample(
        t=round(time.time() - t0, 1),
        phase=phase,
        timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        obligations_opened=total(s, COUNTERS[0]),
        obligations_discharged=total(s, COUNTERS[1]),
        obligations_discharged_late=total(s, COUNTERS[2]),
        obligations_deadline_missed=total(s, COUNTERS[3]),
        obligations_outstanding=total(s, GAUGES[0]),
        obligations_overdue=total(s, GAUGES[1]),
        http_p99_ms=windowed,
        http_p99_lifetime_ms=evaluate_p99_lifetime(s),
        http_requests=reqs,
        http_5xx=errs,
        client_ok=ok,
        client_failed=failed,
        client_p_max_ms=round(pmax, 1),
    )


def run_phase(phase: Phase, t0: float, tick_s: float, rps: int) -> None:
    print(f"\n-- {phase.name.upper()} ({phase.seconds:.0f}s) "
          f"{'-' * max(0, 50 - len(phase.name))}")
    if phase.before:
        print(f"  $ docker compose {phase.before} case-management")
        subprocess.run(COMPOSE + [phase.before, "case-management"],
                       check=False, capture_output=True)

    end = time.time() + phase.seconds
    while time.time() < end:
        tick_end = time.time() + tick_s
        ok = failed = 0
        pmax = 0.0
        # Spread the tick's requests evenly rather than bursting them, so the
        # rolling p99 reflects steady load instead of a queue forming and
        # draining inside each tick.
        gap = tick_s / max(rps, 1)
        for _ in range(rps):
            good, ms = post_transaction()
            ok += good
            failed += not good
            pmax = max(pmax, ms)
            time.sleep(max(0.0, gap - ms / 1000.0))

        try:
            sample = take_sample(t0, phase.name, (ok, failed, pmax))
        except Exception as exc:
            print(f"  !! scrape failed: {exc}", file=sys.stderr)
            time.sleep(max(0.0, tick_end - time.time()))
            continue

        phase.samples.append(sample)
        print(f"  t={sample.t:6.1f}s  "
              f"opened={sample.obligations_opened:5.0f} "
              f"discharged={sample.obligations_discharged:5.0f} "
              f"overdue={sample.obligations_overdue:4.0f} "
              f"missed={sample.obligations_deadline_missed:4.0f} | "
              f"p99w={sample.http_p99_ms:6.1f}ms "
              f"5xx={sample.http_5xx:.0f}")

        time.sleep(max(0.0, tick_end - time.time()))


# -----------------------------------------------------------------------------
# Reporting
# -----------------------------------------------------------------------------

def summarise(phases: list[Phase]) -> None:
    print("\n" + "=" * 78)
    print("RESULT -- same fault, two SLI families, opposite verdicts")
    print("=" * 78)

    def delta(p: Phase, attr: str) -> float:
        if not p.samples:
            return 0.0
        return getattr(p.samples[-1], attr) - getattr(p.samples[0], attr)

    def mean(p: Phase, attr: str) -> float:
        vals = [getattr(s, attr) for s in p.samples
                if getattr(s, attr) == getattr(s, attr)]
        return sum(vals) / len(vals) if vals else float("nan")

    def peak(p: Phase, attr: str) -> float:
        return max((getattr(s, attr) for s in p.samples), default=0.0)

    print(f"\n{'PHASE':<12}{'p99 (ms)':>10}{'5xx':>8}{'opened':>9}"
          f"{'dischgd':>9}{'late':>7}{'MISSED':>8}{'peak overdue':>14}")
    print("-" * 78)
    for p in phases:
        if not p.samples:
            continue
        print(f"{p.name:<12}{mean(p, 'http_p99_ms'):>10.1f}"
              f"{delta(p, 'http_5xx'):>8.0f}"
              f"{delta(p, 'obligations_opened'):>9.0f}"
              f"{delta(p, 'obligations_discharged'):>9.0f}"
              f"{delta(p, 'obligations_discharged_late'):>7.0f}"
              f"{delta(p, 'obligations_deadline_missed'):>8.0f}"
              f"{peak(p, 'obligations_overdue'):>14.0f}")

    base = next((p for p in phases if p.name == "baseline"), None)
    fault = next((p for p in phases if p.name == "fault"), None)
    if not (base and fault and base.samples and fault.samples):
        return

    p99_base, p99_fault = mean(base, "http_p99_ms"), mean(fault, "http_p99_ms")
    # A metric that was never collected must not be reported as a metric that
    # did not move. NaN here means the series was absent, which is a failed
    # measurement, not evidence about the latency family.
    p99_missing = p99_base != p99_base or p99_fault != p99_fault
    p99_change = (((p99_fault - p99_base) / p99_base * 100.0)
                  if (not p99_missing and p99_base) else float("nan"))
    errs = delta(fault, "http_5xx")
    missed = delta(fault, "obligations_deadline_missed")
    overdue = peak(fault, "obligations_overdue")

    # A latency SLI is judged breached only on a change large enough that an
    # operator would act on it. 20% is generous to the latency SLI on purpose:
    # the claim is stronger if the threshold favours the signal we expect to
    # fail.
    latency_breached = (not p99_missing) and abs(p99_change) > 20.0
    error_breached = errs > 0
    deadline_breached = missed > 0 or overdue > 0

    print("\nDuring the fault window:")
    if p99_missing:
        print("  latency  SLI  NO DATA -- the p99 series was not collected."
              "\n                This run says nothing about the latency family.")
    else:
        print(f"  latency  SLI  p99 {p99_base:.1f} -> {p99_fault:.1f} ms "
              f"({p99_change:+.1f}%)      "
              f"{'BREACHED' if latency_breached else 'not breached'}")
    print(f"  error    SLI  {errs:.0f} server errors"
          f"{'':>22}{'BREACHED' if error_breached else 'not breached'}")
    print(f"  deadline SLI  {missed:.0f} missed, {overdue:.0f} peak overdue"
          f"{'':>13}{'BREACHED' if deadline_breached else 'not breached'}")

    print()
    if p99_missing:
        print("  INVALID: the latency series was not collected, so the")
        print("  comparison this run exists to make cannot be made. Fix the")
        print("  metric extraction and re-run before reporting anything.")
    elif deadline_breached and not latency_breached and not error_breached:
        print("  RQ2 demonstrated: the deadline SLI detected a fault that the")
        print("  latency and error SLIs were structurally unable to see.")
    elif not deadline_breached:
        print("  INCONCLUSIVE: no deadline breach recorded. Was the fault window")
        print("  longer than the obligation window plus one sweep interval?")
        print("  Check AML_OBLIGATION_WINDOW_SECONDS in docker-compose.rq2.yml.")
    else:
        print("  MIXED: the latency or error SLI also moved. Check whether the")
        print("  load generator itself was affected by stopping case-management.")


def write_csv(phases: list[Phase], out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = [s for p in phases for s in p.samples]
    if not rows:
        raise SystemExit("no samples collected -- nothing to write")
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(asdict(rows[0])))
        w.writeheader()
        for r in rows:
            w.writerow(asdict(r))
    return out


def plot(phases: list[Phase], out: Path) -> Path | None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("  (matplotlib not installed -- skipping figure)")
        return None

    rows = [s for p in phases for s in p.samples]
    t = [s.t for s in rows]

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(9, 6), sharex=True)

    ax1.plot(t, [s.http_p99_ms for s in rows], color="tab:green", label="p99 latency (ms)")
    ax1.set_ylabel("p99 (ms)")
    ax1.set_title("What the latency SLI sees")
    ax1.legend(loc="upper left")
    ax1.grid(alpha=0.3)

    ax2.plot(t, [s.obligations_overdue for s in rows],
             color="tab:red", label="obligations overdue")
    ax2.plot(t, [s.obligations_deadline_missed for s in rows],
             color="tab:orange", linestyle="--", label="deadline misses (cumulative)")
    ax2.set_ylabel("count")
    ax2.set_xlabel("seconds since start")
    ax2.set_title("What the deadline SLI sees -- same fault, same window")
    ax2.legend(loc="upper left")
    ax2.grid(alpha=0.3)

    fault = next((p for p in phases if p.name == "fault"), None)
    if fault and fault.samples:
        for ax in (ax1, ax2):
            ax.axvspan(fault.samples[0].t, fault.samples[-1].t,
                       color="red", alpha=0.08)
            ax.annotate("case-management stopped",
                        xy=(fault.samples[0].t, ax.get_ylim()[1] * 0.9),
                        fontsize=8, color="darkred")

    fig.tight_layout()
    fig.savefig(out, dpi=150)
    return out


# -----------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--baseline", type=float, default=60, help="healthy seconds")
    ap.add_argument("--fault", type=float, default=120,
                    help="seconds with case-management stopped; must exceed the "
                         "obligation window plus one sweep interval")
    ap.add_argument("--recovery", type=float, default=90, help="seconds after restart")
    ap.add_argument("--tick", type=float, default=5.0, help="sample interval (s)")
    ap.add_argument("--rps", type=int, default=2, help="transactions per tick")
    ap.add_argument("--no-infra", action="store_true",
                    help="assume the stack is already running")
    ap.add_argument("--out", default=None, help="output directory")
    args = ap.parse_args()

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    outdir = Path(args.out) if args.out else REPO / "eval" / "rq2" / stamp

    if not args.no_infra:
        print("Starting the stack (first run builds images -- this takes a while)")
        subprocess.run(COMPOSE + ["up", "-d", "--build"], check=True)

    print("\nWaiting for services")
    if not (wait_healthy(TM, "transaction-monitoring")
            and wait_healthy(CM, "case-management")):
        print("\nAborting: bring the stack up manually and retry with --no-infra",
              file=sys.stderr)
        return 1

    # Warm up the JIT and the connection pools. Without this the first samples
    # carry startup cost and the baseline p99 is inflated, which would make the
    # fault phase look artificially calm by comparison.
    print("\nWarming up (15s, discarded)")
    warm_end = time.time() + 15
    while time.time() < warm_end:
        post_transaction()
        time.sleep(0.5)

    phases = [
        Phase("baseline", args.baseline),
        Phase("fault", args.fault, before="stop"),
        Phase("recovery", args.recovery, before="start"),
    ]

    t0 = time.time()
    try:
        for p in phases:
            run_phase(p, t0, args.tick, args.rps)
    except KeyboardInterrupt:
        print("\nInterrupted -- writing what was collected", file=sys.stderr)
    finally:
        # Always restore the stopped service, including on Ctrl-C. Leaving
        # case-management down would silently corrupt the next run's baseline.
        subprocess.run(COMPOSE + ["start", "case-management"],
                       check=False, capture_output=True)

    summarise(phases)

    csv_path = write_csv(phases, outdir / "samples.csv")
    print(f"\nCSV:    {csv_path}")
    if fig := plot(phases, outdir / "rq2_deadline_vs_latency.png"):
        print(f"Figure: {fig}")

    (outdir / "config.json").write_text(json.dumps({
        "baseline_s": args.baseline, "fault_s": args.fault,
        "recovery_s": args.recovery, "tick_s": args.tick, "tx_per_tick": args.rps,
        "obligation_window_s": 30, "sweep_interval_ms": 5000,
        "note": "window and sweep values come from docker-compose.rq2.yml and "
                "must be reported with any result derived from this run",
    }, indent=2), encoding="utf-8")
    print(f"Config: {outdir / 'config.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
