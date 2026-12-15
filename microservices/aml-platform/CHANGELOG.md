# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased] — regulatory obligation ledger

### Added — the obligation ledger
- `AlertObligation` aggregate in Transaction Monitoring. One obligation per
  raised alert: alert id, transaction id, customer id, `raised_at`, `deadline`.
  Pure domain — no Spring, no JPA, no Micrometer.
- `alert_obligations` table (`V4__alert_obligations.sql`), written in the **same**
  transaction as the alert and its outbox row. Partial indexes for the sweep's
  query and for the two gauges.
- `ObligationLedgerService` — opens, discharges and sweeps; owns the meters.
- `ObligationSweepScheduler` — the schedule only. The logic stays in the
  application layer so the sweep can be tested against a fixed clock.
- Discharge on `CaseOpened`. A discharge after the deadline is recorded as
  *discharged late*, which is a distinct fact from a breach.
- `breach_recorded_at`, so a breach is counted exactly once no matter how many
  sweeps observe it. Without it the metric would measure the sweep interval.
- Signals: `aml_obligations_{opened,discharged,discharged_late,deadline_missed}_total`,
  the `aml_obligations_{outstanding,overdue}` gauges, and
  `aml_obligation_discharge_seconds`.

### Why
A deadline miss cannot be detected on the request path, because the defining
symptom is that the request path is never entered again. When the outbox
dispatcher stalls or the consumer commits its offset and crashes, `evaluate`
keeps answering 200 in single-digit milliseconds, p99 stays flat, the error rate
stays zero, and no case is ever opened. `BUSINESS_LOGIC.md` §3.7 has the full
account.

### Verified
- `AlertObligationTest` — discharge, undischarged and breach-recording
  behaviour, including that a second sweep does not re-count a breach.

---

## [0.4.0] — AIOps pipeline, Kubernetes deployment, evaluation harness

### Added — the AIOps pipeline
- Seven Spring Boot services under `aiops/`: `telemetry-collector`,
  `stream-processor` (Kafka Streams), `decision-engine`, `remediation-engine`,
  `alerting-service` (SSE), `feedback-service`, `agent-service`.
- Two Python services under `ml/`: `ml-engine` (IsolationForest detection) and
  `llm-engine` (narration through a local quantized Qwen2.5 via Ollama, with a
  LoRA adapter trained from `aiops.outcomes`).
- React dashboard with live incident stream over SSE.
- Every stage is a pure function of a Kafka topic, so a stage can be replaced or
  run offline against recorded input without touching its neighbours.

### Added — Kubernetes
- Four namespaces: `aml`, `aiops`, `data`, `monitoring`. Manifests in
  `infrastructure/k8s/`, Helm charts per AML service in `infrastructure/helm/`.
- Thirteen images through a local registry. `make k8s-full` deploys the lot;
  `make help` lists every target.
- `fullDemo.md` — the narrated end-to-end deployment with verification at each
  step; `Dockerbuild.md` for images and the registry; `fix/` for thirteen
  incident write-ups from bringing this up on Docker Desktop.

### Added — evaluation harness (`eval/`)
- Fault injection across four classes. Two are Chaos Mesh custom resources
  (`NetworkChaos`, `StressChaos`); two are Kubernetes API operations Chaos Mesh
  does not model (ConfigMap patch, scale-to-zero). They are recorded distinctly
  and must be described distinctly.
- Ground truth read back from the cluster: `inject.py` confirms T0 from the Chaos
  Mesh `AllInjected` condition or a Deployment status condition. A trial whose
  injection cannot be confirmed is `unverified` and the scorer drops it.
- Collection from Prometheus, Loki, Tempo and `alerting-service`; an unavailable
  signal stays `None` end to end and is counted as an exclusion rather than
  zero-filled.
- Scoring with bootstrap confidence intervals, per-fault-class breakdowns,
  baseline comparisons and first-class failure cases.
- Provenance on every artifact — commit SHA, dirty flag, cluster topology,
  config hash, library versions. `score.py` refuses to read a file without one.
- `plot_fig5.py` writes the figure and the LaTeX values file, and fails closed on
  an empty `results/scored/`.
- `eval/tests/test_scoring.py` — scores a fixture whose answer is known in
  advance, including that a missed detection is counted as a miss rather than
  dropped from the denominator.
- `eval/RUNBOOK.md` — cold machine to scored campaign, with measured timings and
  the preflight gates.

### Verified
- Run `20260909T185752Z-103d54`: 9 trials scored of 9 collected, 0 excluded,
  three fault classes at three trials each. Detection F1 0.28 / 0.22 / 0.25
  across the three signal modalities, intervals overlapping. Root-cause top-1
  0.44 / 0.33 / 0.33. Sampling sweep across five rates: p99 25 ms → 30 ms,
  throughput unchanged.

---

## [0.3.0] — third service + synchronous contract pattern

### Added — Customer / KYC bounded context
- New `customer-kyc` service. Master data store for customer identity,
  verification status, and risk profile.
- `Customer` aggregate with full lifecycle state machine (PENDING →
  IN_PROGRESS → VERIFIED, with REJECTED as terminal and PERIODIC_REVIEW
  as a re-verification cycle).
- `RiskProfile` value object with cross-field invariant: a sanctioned
  customer must be in PROHIBITED tier (enforced in code AND as a DB
  CHECK constraint).
- `CustomerRiskUpdated` cross-context event, published only when
  outward-facing fields actually change (no spam).
- Same outbox pattern as the other services for event publication.
- Helm chart with the tightest SLOs in the platform (P99 < 150ms) —
  KYC is on the hot path of every transaction evaluation.

### Added — synchronous contract pattern (the architectural delta)
- `KycClient` in both Monitoring and Case Management — both services
  consume `GET /api/v1/customers/{id}` synchronously.
- Two consumer-side Pact tests (one per consumer) declare expected
  response shape with different field subsets.
- One provider-side Pact test in customer-kyc verifies it satisfies
  ALL consumer expectations.
- Demonstrates the **two contract types in one platform**: async Kafka
  (Pact-locked) for state-change propagation, sync HTTP (Pact-locked)
  for slow-changing master data lookups.

### Verified
- 59 pure-Java domain classes compile clean (up from 41 in v0.2).
- 27 KYC domain assertions pass (lifecycle, validation, no-op
  detection, sanctioned-implies-prohibited invariant).
- 12 three-service end-to-end assertions pass: KYC PEP designation →
  Monitoring rule evaluation finds high-risk → AlertRaised published
  → Case opened with same customerId → investigator escalates → SAR
  filed. The same `customerId` threads through all three services.

## [0.2.0] — production-correctness pass

### Added — messaging guarantees
- **Transactional outbox pattern** in both services. Domain events are
  written to an `outbox` table in the same DB transaction as the
  aggregate, then forwarded to Kafka by a scheduled `OutboxDispatcher`.
  Eliminates the commit-then-send race that the previous direct
  publisher had.
- **Consumer idempotency** via a `processed_events` table in
  case-management. Duplicate `AlertRaised` deliveries are detected and
  skipped, ensuring exactly-one Case per alert.
- `OutboxDispatcher` uses `FOR UPDATE SKIP LOCKED` so multiple
  instances run safely in parallel.

### Added — tests
- `TransactionRepositoryAdapterIT` — Testcontainers integration test
  for the monitoring service's JPA adapter, including the
  customer/window query that powers velocity & structuring rules.
- `OutboxIT` — verifies that the outbox publisher writes correct rows
  with valid JSONB payloads, exercised against real Postgres.
- `AlertRaisedListenerTest` — unit-tests the listener's idempotency
  behaviour, including a 100-thread concurrency race.

### Changed
- Both Kafka producers now use `KafkaTemplate<String, String>` (sending
  pre-serialised JSON) instead of `KafkaTemplate<String, DomainEvent>`.
  This decouples wire format from Java types: what's in the outbox is
  the same JSON byte-for-byte that goes to Kafka.
- `application.yml` exposes outbox tuning knobs:
  `aml.outbox.poll-interval-ms`, `batch-size`, `send-timeout-seconds`.
- `BUSINESS_LOGIC.md` adds section 7 ("Messaging guarantees") covering
  the production-correctness story in business terms.

### Verified
- 41 pure-Java domain classes compile clean against JDK 21.
- 9 end-to-end integration assertions pass (suspicious tx → rules fire
  → alert raised → event has unique eventId → first delivery opens a
  case → duplicate deliveries are detected → distinct events open
  distinct cases → causal chain preserved).
- 5 idempotency invariants pass, including a 100-thread concurrency
  race where exactly one thread wins.

## [0.1.0] — initial release

- Two bounded contexts implemented: Case Management and Transaction
  Monitoring.
- Strict hexagonal architecture enforced by ArchUnit.
- Domain-Driven Design with rich aggregates, value objects, and
  domain events.
- Specification-pattern rule engine with four real AML rules
  (HighValue, Velocity, Structuring, HighRiskCorridor).
- Pact contract tests on both sides of the AlertRaised event.
- Property-based tests for the rule engine combiner.
- Pitest mutation testing on both domain layers (≥85% threshold).
- Helm charts for both services with HPA, PDB, NetworkPolicy,
  ServiceMonitor.
- docker-compose with Postgres-per-service, Kafka, Prometheus,
  Tempo, Loki.
- Full GitHub Actions CI: build → test → contract → integration →
  Docker.
