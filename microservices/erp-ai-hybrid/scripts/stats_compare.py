#!/usr/bin/env python3
"""
Compare two experiment result sets (e.g. baseline vs AI-hybrid latencies).
Reports median, p95, p99, Mann-Whitney U p-value, and Cliff's delta —
the statistical treatment expected by IEEE/ACM reviewers for non-normal
latency distributions.

Usage: python3 stats_compare.py baseline.csv treatment.csv --column latency_ms
"""
import argparse
import csv
import statistics as stats

from scipy.stats import mannwhitneyu


def load(path, column):
    with open(path) as f:
        return [float(row[column]) for row in csv.DictReader(f) if row.get(column)]


def cliffs_delta(a, b):
    gt = sum(1 for x in a for y in b if x > y)
    lt = sum(1 for x in a for y in b if x < y)
    return (gt - lt) / (len(a) * len(b))


def pct(vals, p):
    vals = sorted(vals)
    k = (len(vals) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (k - lo)


def describe(name, vals):
    print(f"{name}: n={len(vals)} median={stats.median(vals):.1f} "
          f"p95={pct(vals, 95):.1f} p99={pct(vals, 99):.1f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("baseline")
    ap.add_argument("treatment")
    ap.add_argument("--column", default="latency_ms")
    args = ap.parse_args()

    a, b = load(args.baseline, args.column), load(args.treatment, args.column)
    describe("baseline ", a)
    describe("treatment", b)

    u, p = mannwhitneyu(a, b, alternative="two-sided")
    d = cliffs_delta(a, b)
    mag = ("negligible" if abs(d) < 0.147 else "small" if abs(d) < 0.33
           else "medium" if abs(d) < 0.474 else "large")
    print(f"\nMann-Whitney U={u:.0f}, p={p:.4g}")
    print(f"Cliff's delta={d:.3f} ({mag})")


if __name__ == "__main__":
    main()
