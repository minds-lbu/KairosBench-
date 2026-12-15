# BPMN process models

Tool-openable **BPMN 2.0 XML** for the testbed's key business processes. Each
`.bpmn` file carries both the semantic model and the diagram layout (BPMN-DI),
so it renders directly in [Camunda Modeler](https://camunda.com/download/modeler/),
[bpmn.io](https://demo.bpmn.io/) (drag the file onto the page), or the VS Code
*BPMN Editor* extension. These are **documentation models** (`isExecutable="false"`),
not deployable workflows.
do
| File | Process | Request class | Mirrors |
|---|---|---|---|
| `order-saga.bpmn` | Place-order saga (customer→product→inventory→credit) with compensation | A | `OrderController.create()` |
| `order-lifecycle.bpmn` | Fulfilment state machine CONFIRMED→…→DELIVERED / CANCELLED | A | `OrderController.advance()` / `cancel()`, `data/knowledge/order-states.md` |
| `ai-hybrid-nl-lookup.bpmn` | NL order lookup via the AI path (extract orderId → DB) | A′ | `OrderController.nlLookup()` |
| `ai-hybrid-sync-assist.bpmn` | Synchronous assist with circuit breaker + fail_open/fail_closed | B | `AssistController.assist()`, `RagService` |
| `ai-hybrid-async-assist.bpmn` | Event-driven assist over Kafka (`assist.requests`/`assist.responses`) | B | `AssistController.submit()/poll()/onResponse()`, `rag-worker` |

## Notes tying the models to the methodology

- **Single AI choke point.** Every AI-touching model routes through the
  llm-gateway — no ERP process reaches rag/mock-llm directly. (Project invariant.)
- **Sync vs async share one RAG pipeline.** In `ai-hybrid-async-assist.bpmn` the
  worker's *RAG pipeline* task is annotated "shared with sync path" — Benchmark 6
  varies only the communication pattern (RQ3/RQ4).
- **Failure semantics** (`ai-hybrid-sync-assist.bpmn`): the fail_open (200, empty
  answer) vs fail_closed (503) branches are the Benchmark 5 (RQ4) contrast.
- **Class A′ = same information goal as `GET /orders/{id}`**, reached via the AI
  path; extraction runs on the user query (mock-llm: first integer; local-llm:
  model prompt + regex fallback).

Keep these in sync with the code when the flows change — they are cited from the
paper's architecture section.
