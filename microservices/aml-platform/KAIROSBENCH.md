# KairosBench: the regulatory context

This application is one of the three in the [KairosBench](../../README.md)
suite. It occupies the **regulatory** time-sensitivity context and carries AI
workload class **A4** (AI in the control loop). This file covers what a
measurement campaign here produces, how to run one, and what is known to be
wrong with the result if you read it carelessly. The shared protocol lives in
the harness, in [`docs/campaign.md`](../../docs/campaign.md); nothing here
repeats it.

Two experiments run against this application, each documented in full:

- [experiment 1 — the obligation deadline](../../docs/experiment-obligation-deadline.md):
  one fault, two indicator families, opposite verdicts.
- [experiment 2 — the regulatory detection matrix](../../docs/experiment-regulatory-detection-matrix.md):
  the common taxonomy across seven configurations. Fills the regulatory rows.

    $env:KB_HOME = (Resolve-Path ..\..).Path   # PowerShell; bash: export KB_HOME=$(cd ../.. && pwd)
    python scripts/kb_campaign.py --check     # preconditions
    python scripts/kb_campaign.py             # the regulatory matrix, ~2.6 h
    python scripts/kb_campaign.py --analyse   # cells from the runs on disk

## What this application is for, in the suite

Every prior microservice benchmark suite is interactive: the workload is
latency-critical and the question an indicator answers is "how fast". Here the
obligation is different. An alert raised by transaction monitoring must result
in an open case within a compliance window. A fault can leave p99 latency
completely flat while the work silently stops behind it — the transaction is
accepted, the alert is raised, and the case is never opened.

That is why the obligation ledger exists, and why it is counted by a scheduled
sweep rather than in a request handler. The failure being detected is "the work
never happens", and nothing on the request path can observe it, because the
request path is never entered again. Any design that instruments only handlers
is structurally incapable of seeing it.

## What a campaign here measures

`regulatory-detection-matrix` applies the suite's common fault taxonomy and
records, per fault, which indicator family breached its objective and how long
it took. Seven configurations, three repetitions, randomised order.

| Fault | Target | Mechanism |
|---|---|---|
| F1 latency injection | postgres-monitoring | Toxiproxy `latency`, 100 ms + 50 ms jitter |
| F2 error injection | postgres-monitoring | Toxiproxy `reset_peer`, at 0.25 and at 1.0 |
| F3 resource exhaustion | transaction-monitoring, then case-management | CPU load inside the container's cgroup |
| F4 network partition | case-management | detached from the container network |
| F5 dependency stall | kafka | `docker pause` — sockets stay open, nothing is refused |

**The database is the target of F1 and F2 because this application has no
synchronous service-to-service hop on the ingestion path.** `evaluate` is a
single database transaction — transaction row, history query, alert, outbox
row, obligation row — and the Kafka publication is behind that outbox. The
declared dependency on `customer-kyc` is never called at runtime: `KycClient`
exists and no code path invokes it. The first version of the fault mapping
targeted it and injected a fault that reached nothing. If you add a real
synchronous hop later, move F1 and F2 onto it.

**F3 is run at two targets on purpose**, one on the synchronous request path
and one on the asynchronous discharge path. Without that pair, a difference
between rows could be attributed to where the fault landed rather than to what
it was.

## What it found

Full detail, provenance and deviations: [`docs/campaign-log.md`](../../docs/campaign-log.md),
run 004. In short, which family sees a fault is decided by where the fault
lands, not by what it is:

- **F4 and F5 arrest the discharge path.** No 5xx in any window of any
  repetition; entry-point p99 moves by −0.15 and +0.57 baseline standard
  deviations against a 500 ms objective it never approaches. The deadline
  indicator fires at 35 s, which is the earliest arithmetically possible moment
  given a 30 s obligation window.
- **F1 and F2 land on the request path and the conventional families work.**
  p99 rises from 20 ms to 1.44 s under F1; under total datastore loss the error
  family fires at 8 s.
- **Under total datastore loss the deadline family correctly reports nothing.**
  No transaction is accepted, so no obligation is opened, and there is nothing
  for a deadline to be missed on. Work that never starts is invisible to a
  deadline indicator in the same way that work that never finishes is invisible
  to a latency one.
- **F2 at the 0.25 rate was absorbed entirely.** Every reset connection was
  re-established by the pool; not one request failed. A fault that never
  reaches an indicator must not be reported as one the indicator missed.

## Two things to know before you read a number

**The clock is compressed.** `infrastructure/docker-compose.rq2.yml` sets the
obligation window to 30 s and the sweep to 5 s, against production defaults of
300 s and 10 s. The mechanism under test is unchanged; only the clock is
faster. Times-to-detect scale with the window and should be read as multiples
of it. Two constraints survive the compression and must keep doing so: sweep
below the window, and sweep below the scrape interval.

**`pipeline-completeness` currently fires when nothing is wrong.** Its
objective is `>= 0.99` over a trailing window that holds about 24 obligations
at the campaign's offered load, so a single obligation still in flight puts the
ratio at 0.958. Under F1 that happens intermittently and the cell reads as a
detection. Nothing is lost and nothing is late. The indicator is
pre-registered, so it is reported as measured rather than quietly
re-specified.

## What the harness changes about the deployment

Both are in force in **every phase of every run, baseline included**, so they
are part of the measured baseline rather than part of any fault:

- **Toxiproxy** carries transaction-monitoring → Postgres, so F1 and F2 can be
  injected on a connection rather than in application code.
- **A 1 CPU cap** on transaction-monitoring and case-management, without which
  a CPU burner competes with the JVM for twelve host cores and produces no
  measurable pressure.

Neither is present in a normal deployment, and neither is in this
application's own files: they live in
[`faults/docker/aml-platform.override.yml`](../../faults/docker/aml-platform.override.yml),
because the application is not modified to be measured.

## Provenance

The harness writes `provenance.json` per campaign: the commit, the branch, the
list of modified tracked files, a digest of the fully merged compose
configuration, the Docker version, the host, the schedule and the randomised
order. It refuses to start if any modified tracked file is service code — the
declared commit would then not describe what runs — and `--allow-dirty
'<reason>'` records the diff beside the results instead of relaxing the check.

[`apps/aml-platform.yaml`](../../apps/aml-platform.yaml) declares
`commit: 8dff411fa1b94aea31775952865cf69c26a2f50f`, the state run 004 measured.

## The other script beside this one

`scripts/rq2_obligation_demo.py` predates the harness. It injects one fault by
stopping the consumer and produces the obligation-deadline figure end to end.
It is the cheapest way to see the mechanism, and it is what runs 001–003 in the
campaign log came from. It is not part of the matrix and populates no cell.
