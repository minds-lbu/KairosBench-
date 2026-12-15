# Architecture

This document explains **how the code is organised** and **why**. For the domain
model itself, read [`BUSINESS_LOGIC.md`](BUSINESS_LOGIC.md); for what the
platform is measured with, [`../eval/README.md`](../eval/README.md).

It covers three layers that are built to different standards on purpose:

| Layer | Where | Standard it is held to |
|---|---|---|
| AML services | `services/` | Strict hexagonal, boundaries enforced by ArchUnit, mutation-tested domain |
| AIOps pipeline | `aiops/`, `ml/`, `dashboard/` | Conventional Spring Boot and Python services; layered, not hexagonal |
| Evaluation harness | `eval/` | Python, fails closed, provenance-stamped output |

The AML services are the system under test, so their structure is part of the
claim. The pipeline observes them and the harness measures the pipeline; both are
instruments and are engineered as instruments.

---

## 1. Hexagonal architecture in one picture

```
   ┌─────────────────────────────────────────────────────────────┐
   │                    infrastructure/                          │
   │                                                             │
   │  ┌─────────────┐   ┌──────────────┐   ┌──────────────────┐  │
   │  │   api/      │   │ persistence/ │   │   messaging/     │  │
   │  │  REST,      │   │  JPA entity  │   │  Kafka producer  │  │
   │  │  exception  │   │  + adapter   │   │  + span events   │  │
   │  │  handler    │   │              │   │                  │  │
   │  └──────┬──────┘   └──────┬───────┘   └────────┬─────────┘  │
   │         │                 │                     │            │
   │         │   implements    │  implements         │            │
   │         │   inbound port  │  outbound port      │            │
   │  ┌──────▼─────────────────▼─────────────────────▼────────┐   │
   │  │                    application/                      │   │
   │  │    CaseApplicationService                            │   │
   │  │      ↑ uses domain                                   │   │
   │  │      ↓ depends on ports (interfaces)                 │   │
   │  │                                                      │   │
   │  │   ports:                                             │   │
   │  │     CaseRepository                                   │   │
   │  │     DomainEventPublisher                             │   │
   │  │   commands:                                          │   │
   │  │     OpenCaseCommand, AssignCaseCommand, ...          │   │
   │  │                                                      │   │
   │  │   ┌────────────────────────────────────────────┐     │   │
   │  │   │                domain/                     │     │   │
   │  │   │   Case (aggregate root)                    │     │   │
   │  │   │   CaseStatus, RiskScore, CaseId            │     │   │
   │  │   │   CaseOpened, CaseAssigned, ...            │     │   │
   │  │   │                                            │     │   │
   │  │   │   ZERO dependencies on Spring or JPA       │     │   │
   │  │   └────────────────────────────────────────────┘     │   │
   │  └──────────────────────────────────────────────────────┘   │
   └─────────────────────────────────────────────────────────────┘
```

**The dependency rule**: arrows point inward. The domain knows nothing
about the application; the application knows nothing about
infrastructure; infrastructure knows about both.

This is enforced by ArchUnit at build time. See
`HexagonalArchitectureTest.java`.

---

## 2. Why three layers and not "just put it in a service"

The honest answer: a single-layer Spring service is fine for small
projects. This three-layer split earns its keep when:

- **The domain is non-trivial.** Anti-money laundering has dense rules
  and a vocabulary the business uses. Encoding those rules as plain
  Java methods on the aggregate makes them readable to compliance
  staff and trivially testable.
- **The codebase will live for years.** The PhD timeline is 3+ years.
  Any layering shortcut taken now will be paid for later when the
  framework version changes or a new persistence target appears.
- **Tests need to run fast.** A `Case` test instantiates a plain Java
  object — no Spring context, no database. The full domain test suite
  runs in seconds, which is what makes meaningful TDD sustainable.

If those three conditions don't apply, drop the layers. Cargo-culting
hexagonal architecture into a 200-line CRUD app is the kind of thing
junior engineers do to look senior.

---

## 3. Module breakdown

### `domain/`

The pure business model. **Allowed to import**: nothing outside `java.*`
and the `domain` package itself.

- `model/` — aggregates, entities, value objects, enums
- `event/` — domain events (sealed, exhaustive)
- `exception/` — domain-specific runtime exceptions

Whenever someone wants to add a `@Component` or `@Entity` here, the
ArchUnit test fails the build.

### `application/`

The orchestration layer. **Allowed to import**: `domain`, plus Spring
annotations for `@Service` / `@Transactional`, plus Micrometer for
observability.

- `command/` — input DTOs (records), one per use case
- `port/` — interfaces the domain needs the outside world to provide
- `CaseApplicationService.java` — the use cases themselves

This is **the only layer that imports both Spring and the domain**. It
is also where observability lives, because:

- Tracing is cross-cutting → application-layer concern
- Metrics depend on the use case being executed → application-layer
- The domain stays free of any of this

### `infrastructure/`

The adapters. **Allowed to import**: everything.

- `api/` — REST controllers, exception handlers
- `persistence/` — JPA entities and repository adapters
- `messaging/` — Kafka producers, consumers, and the outbox dispatcher
- `scheduling/` — scheduled drivers (the obligation sweep). Thin by design: the
  schedule lives here, the logic lives in `application/`, so the sweep can be
  tested against a fixed clock without Spring's scheduler.
- `config/` — Spring configuration classes
- `observability/` — bean definitions for Tracer, MeterRegistry, etc.

---

## 4. The dual-class trick: Case and CaseJpaEntity

`Case` is the aggregate. `CaseJpaEntity` is the persistence model.
They live in different packages and serve different purposes:

| | Domain `Case` | `CaseJpaEntity` |
|---|---|---|
| Location | `domain/model/` | `infrastructure/persistence/` |
| Purpose | Encode behaviour | Encode storage |
| Annotations | None | `@Entity`, `@Column`, `@Version` |
| Setters | No (immutable except via methods) | Package-private `apply()` |
| Used in unit tests | Yes (no DB needed) | No |

The `CaseRepositoryAdapter` translates between them. Cost: a small amount
of mapping code. Benefit: the domain is testable without a database, the
storage schema can evolve independently, and ORM quirks (lazy loading,
detached entities) cannot leak into business logic.

This is the **single most important thing** to keep correct. If a future
edit makes `Case` JPA-annotated, you've collapsed two layers into one
and lost the architectural benefit.

---

## 5. Domain events as the integration mechanism

Every state change on `Case` produces a domain event. The application
service then:

1. Persists the aggregate (transactional boundary)
2. Pulls events from the aggregate
3. Publishes them via `DomainEventPublisher`

The `KafkaDomainEventPublisher` adapter does two things at once:

```java
current.event(event.eventType());      // ← span event for traces
current.tag("domain.event.id", ...);   // ← span attribute
kafka.send(topic, key, event);          // ← business event to Kafka
```

This is where the **observability research design** is wired in. The
same event that triggers Reporting service to file a SAR also becomes a
span attribute in the trace. Anomaly-detection features and business
audit trails are produced by the same line of code.

> ✅ **Implemented as of v0.2.** Both Monitoring and Case Management
> now use the **transactional outbox pattern**: events are written to
> an `outbox` table in the same DB transaction as the aggregate, then
> a scheduled `OutboxDispatcher` polls and forwards to Kafka with
> `FOR UPDATE SKIP LOCKED` so multiple workers can run safely.
> Consumers dedup via the `processed_events` table to make
> at-least-once delivery effectively exactly-once.

In Monitoring that transaction carries a third write: the `alert_obligations`
row. Alert, outbox row and obligation commit together or not at all, so the three
can never disagree — an obligation without its alert would be an accounting
error, and an alert without its obligation would be a duty nothing is watching.
What that buys is a signal for the failure mode the outbox exists to survive:
when the dispatcher stalls, latency and error rates stay flat and the obligation
simply never discharges. See `BUSINESS_LOGIC.md` §3.7.

---

## 6. The test pyramid

```
                  ┌─────────────────────────────┐
                  │  Campaign (K8s + chaos + k6)│   ← hours, see eval/
                  └─────────────────────────────┘
              ┌─────────────────────────────────────┐
              │  Contract (Pact — async and sync)   │
              └─────────────────────────────────────┘
          ┌─────────────────────────────────────────────┐
          │  Integration (Testcontainers)               │
          └─────────────────────────────────────────────┘
      ┌─────────────────────────────────────────────────────┐
      │  Application service (mocked ports)                 │
      └─────────────────────────────────────────────────────┘
  ┌─────────────────────────────────────────────────────────────┐
  │  Domain (pure JUnit, jqwik, ArchUnit)                       │  ← ms each
  └─────────────────────────────────────────────────────────────┘
```

Both contract layers are implemented: `AlertRaised` over Kafka, and
`GET /api/v1/customers/{id}` over HTTP with two consumers declaring different
field subsets and one provider verifying against both. The top layer is not a
test in the CI sense — it is the measurement campaign, and it lives in `eval/`.

**Mutation testing** (Pitest) is the senior signal. It runs the test
suite against deliberately-broken copies of the production code. If a
test still passes against a mutant, the test is too weak. The build
target requires ≥85% mutation coverage on `domain.*`.

---

## 7. Bounded context boundaries on the file system

The repository is a Maven multi-module project. Each bounded context
becomes one Maven module under `services/`:

```
services/
├── transaction-monitoring/      ← implemented
├── case-management/             ← implemented
└── customer-kyc/                ← implemented

   payment-initiation, watchlist-screening and regulatory-reporting are
   named in the domain model and have no module. Nothing depends on them.
```

Modules **do not depend on each other directly**. They communicate via:

- **Kafka topics** for asynchronous events
- **HTTP APIs** for synchronous queries
- **Pact contracts** to keep the inter-service interfaces stable

A potential `aml-shared` module is deliberately *not* introduced. Sharing
domain types between bounded contexts defeats the point of having
bounded contexts.

---

## 8. Deployment topology

Each service ships as:

- **One Docker image** (multi-stage build, JRE-only runtime)
- **One Helm chart** with `Deployment`, `Service`, `HPA`, `PDB`,
  `NetworkPolicy`, and `ServiceMonitor`
- **One Postgres database** (separate schema per service — never shared)
- **One or more Kafka topics** owned by the service

In Kubernetes:

- Namespace `aml` — the three AML services
- Namespace `aiops` — the pipeline that observes them, plus Ollama and the
  dashboard
- Namespace `data` — Postgres ×3 and the single-broker Kafka StatefulSet
- Namespace `monitoring` — Prometheus, Grafana, Tempo, Loki
- Namespace `chaos-mesh` — the fault injection layer, present only when a
  campaign is being run

`NetworkPolicy` resources restrict pod-to-pod communication so that
services can only reach the dependencies they actually need. This
matters for both production hygiene and for the research story —
intentional anomaly injection (chaos-mesh) needs a baseline that isn't
already noisy with unrelated traffic.

---

## 9. Decisions that look weird but are deliberate

### `CaseStatus` is an enum, not a class hierarchy

A `sealed class CaseStatus` with subclasses for each state would let us
attach behaviour per state. We don't, because the state-specific
behaviour is small (just allowed transitions) and an enum is far simpler
to persist and serialise. If state-specific behaviour grows beyond a few
methods, this decision should be revisited.

### Domain events are `record` classes, not POJOs

Records give equality by value, immutability, and concise syntax. They
serialise cleanly to JSON. The only constraint is that the JSON
deserializer needs the canonical constructor — which is the default for
Jackson 2.12+.

### The repository port returns `Optional<Case>`, not `Case`

Returning `null` would be the alternative. Optional is more honest about
"this might not exist" and makes the application service's behaviour
explicit (`.orElseThrow(CaseNotFoundException::new)`).

### `riskScore` is `int`, not `BigDecimal`

It's a 0..100 integer score from a rule engine. It is not money. Using
`BigDecimal` for it would be performative.

---

---

## 10. The AIOps pipeline and the harness

These are not part of the hexagonal claim, and pretending otherwise would be
misleading. They are layered Spring Boot and Python services, and they are
structured for a different property: every stage is a pure function of a Kafka
topic, so a stage can be replaced, run offline against recorded input, or removed
from the path without touching its neighbours.

```
telemetry-collector ──► aiops.telemetry.*
                            │
                    stream-processor (Kafka Streams)
                            │
                        aiops.features
                            │
                    ml-engine (Python, IsolationForest)
                            │
                        aiops.incidents ──┬──► alerting-service ──► SSE ──► dashboard
                            │             └──► llm-engine ──► aml.llm.analysis
                    decision-engine
                            │
                        aiops.decisions
                            │
                    remediation-engine (Kubernetes API)
                            │
                        aiops.actions ──► feedback-service ──► aiops.outcomes
```

Two consequences worth knowing before reading a measurement:

- **The pipeline can act on the platform.** `remediation-engine` calls the
  Kubernetes API — `RESTART_POD`, `SCALE_OUT` — and has no cooldown or rate
  limit. It is scaled to zero for the duration of a campaign, because otherwise
  it perturbs the system being measured. That is stated wherever a campaign
  number is reported.
- **Detection is offline in the harness.** `eval/runner/score.py` runs the
  detector over collected telemetry rather than reading the live pipeline's
  verdicts, which is what makes the signal-modality ablation possible: the same
  detector, three different sets of observable signals. The live pipeline and the
  scored detector are the same algorithm and not the same execution.

The harness itself is described in [`../eval/README.md`](../eval/README.md). Its
one architectural rule is that it fails closed: no default value, no fallback, no
demo mode, and no artifact without a provenance stamp.

*This document evolves with the code. When you change architecture,
update here.*
