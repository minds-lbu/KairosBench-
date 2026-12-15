package com.erp.llmgateway;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * LLM Gateway — the single choke point between the ERP core and the AI layer.
 *
 * Hexagonal DDD structure:
 *   domain/        — AssistRequest / AssistResult value objects and the
 *                    FailureMode policy (fail_open vs fail_closed), plus the
 *                    RagPort / AssistQueue / PendingResults outbound ports
 *   application/   — AssistService: sync assist + event-driven submit/poll over
 *                    ONE shared RAG pipeline (framework-light)
 *   infrastructure — circuit-breaker RAG adapter, Kafka queue + response listener,
 *                    in-memory result store, and the REST adapter
 *
 * Invariants: this is the ONLY path from the ERP to the AI layer; sync and async
 * share the same RagPort. See the `ddd` / `tdd` skills and docs/bpmn/.
 */
@SpringBootApplication
public class LlmGatewayApplication {
    public static void main(String[] args) {
        SpringApplication.run(LlmGatewayApplication.class, args);
    }
}
