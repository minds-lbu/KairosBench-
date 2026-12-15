# Architecture

## System under study

```
                                ┌──────────────────────────── ERP core ───────────────────────────┐
                                │                                                                  │
User ─> api-gateway (8080, JWT gate) ┼─> auth-service (8081) ─> PostgreSQL  (issues HS256 JWT)     │
                                │──> customer-service (8082) ─> PostgreSQL  (tier, status, credit) │
                                │──> product-service (8083) ─> PostgreSQL   (price, tax, discounts)│
                                │──> inventory-service (8084) ─> PostgreSQL (reserve/commit/release)│
                                │──> order-service (8085) ──┬─ saga: customer→product→inventory→credit
                                │                           └──> PostgreSQL  (+ order state machine)│
                                └──────────────────────────────────┬───────────────────────────────┘
                                                                   │ (Class A′: nl-lookup)
                                ┌───────────────────────── AI layer│──────────────────────────────┐
                                │                                  ▼                              │
                                │──> llm-gateway (8086) ──sync──> rag-service (8002)              │
                                │        │                            │──> knowledge-service (8001)
                                │        │ async (Benchmark 6B)       └──> local-llm (8004) ─> Ollama
                                │        ▼                                 (or mock-llm 8003, toggle)│
                                │      Kafka ──> rag-worker ──> rag-service ──> Kafka ──> gateway │
                                └─────────────────────────────────────────────────────────────────┘

Observability (measurement instrument only, never a product feature here):
  every service ──OTLP──> otel-collector ──> Tempo (traces) + Prometheus (metrics) ──> Grafana
```

## Design decisions relevant to the paper

- **llm-gateway is the single AI choke point.** All AI traffic crosses one boundary, so failure semantics (fail_open vs fail_closed), timeouts, and the circuit breaker live in exactly one place — making Benchmark 5 a controlled experiment rather than an archaeology exercise.
- **Mock LLM with calibrated lognormal latency** isolates architectural effects from provider noise (the controlled baseline); a real self-hosted LLM (`local-llm` → Ollama) is the ecological-validity path, selected per `LLM_URL`.
- **The ERP core carries real business logic** (persisted; JWT-gated; order saga with credit + reservation compensation and a fulfilment state machine). This is a deliberate departure from treating the ERP as thin scaffolding: a realistic Class-A baseline makes the A-vs-A′ comparison and the RQ1 runtime-coupling graph meaningful, without adding AI to any Class-A path. The AI-hybrid extension remains the contribution.
- **Two AI integration architectures share one RAG pipeline** (sync via llm-gateway, async via Kafka + rag-worker) so Benchmark 6 varies only the communication pattern.
