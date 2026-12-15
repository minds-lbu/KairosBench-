# Experiment 1 — the AML obligation deadline

**One fault, two indicator families, opposite verdicts.** The cheapest real
result in the suite and the one that motivated the rest of it.

| | |
|---|---|
| Application | `aml-platform` (regulatory context, AI class A4) |
| Driver | `aml-platform/scripts/rq2_obligation_demo.py` — predates the harness |
| Fills | Figure 1 and §6.2 "A single instance in detail" |
| Log entries | `campaign-log.md` runs 001, 002, **003** (001 and 002 superseded) |
| Artefacts | `aml-platform/eval/rq2/20260811-083815/` |
| Status | complete and reported |

Shared protocol, provenance rules and the status of every experiment:
[`campaign.md`](campaign.md). Nothing here repeats them.

## The question

Can a fault leave every conventional indicator green while the work the system
exists to do silently stops?

In the regulatory context the obligation is not "respond fast" but "complete
the obligation before its deadline". An alert raised by transaction monitoring
must result in an open case within a compliance window. If the consumer of the
alert stream stops, the producer keeps accepting transactions, keeps evaluating
them and keeps raising alerts — every request still returns 200 in single-digit
milliseconds. No case is ever opened, so every obligation raised during the
outage passes its deadline undischarged.

## What it does

| Phase | Duration | Action | Expected |
|---|---|---|---|
| baseline | 90 s | healthy | obligations open **and discharge** |
| injection | 180 s | `docker compose stop case-management` | obligations open, never discharge; overdue climbs |
| recovery | 120 s | restart | backlog drains as **late** discharges |

Load is one alert-raising transaction class at 2 per 5 s tick. It trips the
high-value and corridor rules, so each transaction raises exactly one alert and
opens exactly one obligation: obligation counts are readable off the request
count with no inference.

`case-management` is restarted in a `finally` block, including on Ctrl-C, so an
interrupted run cannot corrupt the next run's baseline.

## The compressed clock

`aml-platform/infrastructure/docker-compose.rq2.yml` compresses the obligation
window from 300 s to 30 s and the sweep from 10 s to 5 s, so a run takes
minutes rather than half an hour. The mechanism under test is unchanged; only
the clock is faster. Two constraints survive the compression and must keep
doing so:

- **sweep < window**, or a breach could be created and discharged between two
  sweeps and never be counted;
- **sweep < scrape interval**, or the overdue curve is a staircase artefact of
  the sampling rather than a property of the system.

Both values are written into the run's `config.json` and must be reported with
any number derived from the run.

## How to run it

```bash
cd aml-platform
# Ports 8080 8081 8082 9090 3000 3100 3200 9092 must be free.
# First execution builds three Spring Boot images and takes 10-20 min.
python scripts/rq2_obligation_demo.py \
    --baseline 90 --fault 180 --recovery 120 --tick 5 --rps 2
```

`--no-infra` runs against a stack that is already up. Confirm the obligation
gauges read zero before starting: the counters are cumulative, so a backlog
left by a previous run would appear in this one's baseline.

## What it found

78 samples over 390 s. No 5xx response in any phase.

| Phase | Opened | Discharged | Late | Missed | Peak overdue |
|---|---|---|---|---|---|
| baseline (90 s) | 34 | 34 | 0 | 0 | 0 |
| injection (180 s) | 70 | **0** | 0 | **59** | **59** |
| recovery (120 s) | 46 | 120 | 67 | 5 | 66 |

Windowed p99 at the ingestion endpoint: **13.5 ± 4.6 ms** baseline against
**12.4 ± 4.0 ms** during injection — a difference of 1.1 ms, or 0.24 baseline
standard deviations.

| Family | Breached | Time to first breach |
|---|---|---|
| latency | no | — |
| error | no | — |
| deadline | **yes** | **30 s** |

Thirty seconds is the earliest arithmetically possible detection given a 30 s
obligation window, so the sweep added no measurable delay at a 5 s interval.

Every obligation opened was eventually discharged, so no work was lost: the
fault delayed completion rather than destroying it. That distinction is exactly
what a completeness indicator alone would miss and what a deadline indicator
reports.

## Why the flat latency reading is admissible

A flat reading is only evidence if the instrument could have moved. The
windowed estimator spans 9.8–33.4 ms across the run, and the largest single
value anywhere falls *inside* the injection window, so it registers ordinary
fluctuation at a scale well above the 1.1 ms difference between phases.

For contrast, the lifetime percentile recorded in the same run spans only
48.1–50.3 ms and declines monotonically regardless of phase. That column is
retained in the CSV and supports no conclusion about the injection window.

## What it cannot support

One repetition. No statistical test is applied and none would be meaningful.
The obligation window is compressed, and the fault is injected by stopping a
container rather than through the fault taxonomy — closest to F4 but not
identical, since the consumer process is gone rather than unreachable, so its
in-flight work is lost rather than delayed.

**It populates no cell of Table V.** That needs the common taxonomy under the
full protocol, which is [experiment 2](experiment-regulatory-detection-matrix.md).

## Two defects this experiment produced, and what they cost

Both are why the harness looks the way it does.

**Run 001 reported a metric that was never collected as evidence.** The script
read `http_server_requests_seconds{quantile="0.99"}`; Micrometer publishes no
quantile series on this service. The summary computed `abs(nan) > 20.0`, which
is `False`, and printed "latency SLI not breached" — fabricated support for
precisely the claim the paper rests on. Absent data is now a distinct verdict
everywhere in the harness, and `probe.py` enforces it in code.

**Run 002 used an estimator that could not have moved.** Histogram buckets are
cumulative from process start, so a percentile over them is diluted by history:
the p99 fell monotonically across the run and varied by under 1 ms within each
phase. Supporting "latency did not detect this" with an estimator that could
not have risen would be circular. Every percentile in the harness is now
computed over the *delta* in bucket counts between consecutive scrapes.
