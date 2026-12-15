# AIOps reference architecture, and what of it is built

The diagram below is the **reference architecture** — the canonical AIOps
pipeline shape this platform is positioned against. It is not a deployment
diagram, and reading it as one would overstate what is here.

For what actually runs, see the table under the diagram, [`README.md`](README.md)
for the deployed topology, and [`fullDemo.md`](fullDemo.md) for the walkthrough.

---

## The reference shape

```
                        ┌────────────────────────────┐
                        │        Data Sources         │
                        │ (Apps, Infra, Network, DB) │
                        └────────────┬───────────────┘
                                     │
                                     ▼
                    ┌─────────────────────────────────┐
                    │   Observability & Collection    │
                    │  OpenTelemetry / Prometheus     │
                    │  Logs:  Loki                    │
                    │  Traces: Tempo                  │
                    └────────────┬────────────────────┘
                                 │
                                 ▼
                    ┌─────────────────────────────────┐
                    │     Streaming & Ingestion       │
                    │        Apache Kafka             │
                    └────────────┬────────────────────┘
                                 │
                ┌────────────────┴────────────────┐
                ▼                                 ▼
   ┌──────────────────────────┐     ┌──────────────────────────┐
   │   Real-time Processing   │     │     Batch Processing     │
   │     Apache Flink         │     │     Apache Spark         │
   └────────────┬─────────────┘     └────────────┬─────────────┘
                │                                │
                └──────────────┬─────────────────┘
                               ▼
                    ┌────────────────────────────┐
                    │      Data Storage Layer     │
                    │ Elasticsearch (hot data)    │
                    │ S3 / Data Lake (cold data)  │
                    └────────────┬───────────────┘
                                 │
                                 ▼
                    ┌────────────────────────────┐
                    │       AI/ML Engine          │
                    │ TensorFlow / PyTorch        │
                    │ Anomaly Detection           │
                    │ RCA + Event Correlation     │
                    └────────────┬───────────────┘
                                 │
                                 ▼
                    ┌────────────────────────────┐
                    │   Decision & AIOps Logic    │
                    │  Rule Engine + ML Outputs   │
                    └────────────┬───────────────┘
                                 │
        ┌────────────────────────┼────────────────────────┐
        ▼                        ▼                        ▼
┌───────────────┐     ┌──────────────────┐     ┌──────────────────┐
│ Alerting      │     │ Auto-Remediation │     │ Visualization     │
│  ReactJS      │     │ Kubernetes       │     │ Grafana Dashboards│
│  Dashboard    │     │ Runbooks / Argo  │     │                  │
└───────────────┘     └──────────────────┘     └──────────────────┘
        │                        │
        └────────────┬───────────┘
                     ▼
         ┌────────────────────────────┐
         │   Feedback & Continuous ML │
         │ MLflow / Kubeflow          │
         │ Incident + Postmortem Data │
         └────────────────────────────┘
```

---

## What is built, and what stands in for what

| Reference stage | In this platform | Status |
|---|---|---|
| Data sources | The three AML services, instrumented end to end | built |
| Observability & collection | OpenTelemetry SDK, Prometheus, Loki, Tempo, plus `telemetry-collector` pulling from them onto Kafka | built |
| Streaming & ingestion | Kafka — **one broker, KRaft mode, replication factor 1** | built, single node |
| Real-time processing | `stream-processor`, **Kafka Streams rather than Flink**. Same role, far smaller operational surface, and it runs on one node. | substituted |
| Batch processing | — | **not built.** Nothing in the evaluation is batch. |
| Data storage — hot | Elasticsearch (+ Kibana in the Compose profile) | built |
| Data storage — cold | — | **not built.** No S3, no lake. Retention is what Prometheus, Loki and Tempo hold. |
| AI/ML engine | `ml-engine` — scikit-learn IsolationForest, **not TensorFlow or PyTorch**. `llm-engine` runs a quantized Qwen2.5 via Ollama for narration, with a LoRA adapter (PEFT) trained from recorded outcomes. | built, different libraries |
| Decision & AIOps logic | `decision-engine` | built |
| Alerting | `alerting-service` over SSE, React dashboard, `agent-service` chatbot | built |
| Auto-remediation | `remediation-engine` calling the Kubernetes API directly — **no Argo, no runbook engine**. It has no cooldown and no rate limit, and is scaled to zero for the duration of a measurement campaign. | built, with a caveat |
| Visualization | Grafana | built |
| Feedback & continuous ML | `feedback-service` and MLflow. **No Kubeflow.** | built, partial |

Three substitutions are worth being explicit about, because they change what a
result can be read to support:

- **Kafka Streams, not Flink.** The pipeline is a single-node deployment and
  Flink's operator model buys nothing at this scale. Anything the reference
  attributes to distributed stream processing is out of scope here.
- **IsolationForest, not a deep model.** The detection results in `eval/` are
  results for that detector on this telemetry, not for the model family the
  reference names.
- **No batch and no cold storage.** Every quantity measured here comes from a
  window that the live observability stack still holds.
