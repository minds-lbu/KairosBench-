"""
stats-mcp — the repo's statistical protocol as tools (research plane). Used by the
*analyst*. Invariant #6: ≥10 reps, Mann-Whitney U + Cliff's delta, no point comparisons.
Reuses scripts/stats_compare.py rather than re-implementing it.
"""
from __future__ import annotations

import importlib.util
import json
import math
import statistics

from scipy.stats import mannwhitneyu

from servers.common import REPO

from mcp.server.mcpserver import MCPServer  # noqa: E402

_spec = importlib.util.spec_from_file_location("stats_compare", REPO / "scripts" / "stats_compare.py")
stats_compare = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(stats_compare)

MIN_REPS = 10


def magnitude(d: float) -> str:
    a = abs(d)
    return "negligible" if a < 0.147 else "small" if a < 0.33 else "medium" if a < 0.474 else "large"


def compare(a: list[float], b: list[float]) -> dict:
    u, p = mannwhitneyu(a, b, alternative="two-sided")
    d = stats_compare.cliffs_delta(a, b)
    out = {"n": [len(a), len(b)], "median": [statistics.median(a), statistics.median(b)],
           "mann_whitney_u": float(u), "p": float(p), "cliffs_delta": float(d), "magnitude": magnitude(d)}
    if min(len(a), len(b)) < MIN_REPS:
        out["warning"] = f"fewer than {MIN_REPS} repetitions per arm — below the protocol (invariant #6)"
    return out


def compare_csv(baseline: str, treatment: str, column: str = "latency_ms") -> dict:
    return compare(stats_compare.load(baseline, column), stats_compare.load(treatment, column))


def wilson(successes: int, total: int, z: float = 1.96) -> list[float]:
    if total == 0:
        return [0.0, 0.0]
    p = successes / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return [max(0.0, centre - margin), min(1.0, centre + margin)]


def compare_b7(baseline_reports: list[str], treatment_reports: list[str]) -> dict:
    """Per-repetition oracle accuracies of two arms (one /oracle/report JSON per rep)."""
    def load(paths):
        reps = [json.loads(open(p, encoding="utf-8").read()) for p in paths]
        return reps, [r["accuracy"] for r in reps]
    ra, a = load(baseline_reports)
    rb, b = load(treatment_reports)
    pooled = {}
    for name, reps in (("baseline", ra), ("treatment", rb)):
        c, t = sum(r["correct"] for r in reps), sum(r["decisions"] for r in reps)
        pooled[name] = {"correct": c, "decisions": t, "accuracy": c / t if t else 0.0, "wilson_ci": wilson(c, t)}
    return {"accuracy": compare(a, b), "pooled": pooled}


def build() -> MCPServer:
    mcp = MCPServer("erp-stats", instructions=(
        "Compare benchmark arms with the repo's protocol: Mann-Whitney U and Cliff's delta over "
        ">=10 repetitions, Wilson intervals for accuracy. Never report a single-run difference."))

    @mcp.tool()
    def compare_samples(baseline: list[float], treatment: list[float]) -> dict:
        """Mann-Whitney U, p, Cliff's delta and its magnitude for two samples."""
        return compare(baseline, treatment)

    @mcp.tool()
    def compare_csv_column(baseline: str, treatment: str, column: str = "latency_ms") -> dict:
        """The same comparison on a column of two CSV files (e.g. k6 or trace_metrics output)."""
        return compare_csv(baseline, treatment, column)

    @mcp.tool()
    def compare_b7_reports(baseline_reports: list[str], treatment_reports: list[str]) -> dict:
        """Compare two B7 arms from their per-repetition oracle report files."""
        return compare_b7(baseline_reports, treatment_reports)

    @mcp.tool()
    def wilson_interval(successes: int, total: int) -> dict:
        """95 % Wilson score interval for a proportion."""
        return {"ci": wilson(successes, total)}

    return mcp


if __name__ == "__main__":
    build().run()
