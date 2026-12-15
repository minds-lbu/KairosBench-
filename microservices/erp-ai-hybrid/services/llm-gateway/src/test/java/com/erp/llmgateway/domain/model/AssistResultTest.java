package com.erp.llmgateway.domain.model;

import org.junit.jupiter.api.Test;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * The wire shape rag-service actually returns must survive being wrapped, nulls
 * included. On the SYNCHRONOUS path no correlation id is sent, so the pipeline
 * answers {@code "requestId": null} on every healthy Class B request — a null the
 * result has to carry rather than reject.
 */
class AssistResultTest {

    /** The exact healthy sync body from ai/rag-service/pipeline.py#assemble_response. */
    private static Map<String, Object> healthySyncBody() {
        Map<String, Object> raw = new HashMap<>();
        raw.put("answer", "Within 30 days, unopened.");
        raw.put("extracted", Map.of());
        raw.put("sources", List.of(Map.of("id", "policy-1", "title", "Returns", "score", 0.9)));
        raw.put("usage", Map.of("output_tokens", 12));
        raw.put("degraded", false);
        raw.put("requestId", null);   // sync sends no correlation id
        return raw;
    }

    @Test
    void healthySyncResponseIsNotDegraded() {
        AssistResult result = AssistResult.fromRag(healthySyncBody());

        assertThat(result.isDegraded()).isFalse();
        assertThat(result.asResponse())
                .containsEntry("answer", "Within 30 days, unopened.")
                .containsEntry("degraded", false)
                .containsKey("sources");
    }

    @Test
    void nullValuesArePreservedRatherThanRejected() {
        assertThat(AssistResult.fromRag(healthySyncBody()).asResponse())
                .containsEntry("requestId", null);
    }

    @Test
    void degradedPayloadIsReadFromTheBody() {
        assertThat(AssistResult.fromRag(Map.of("degraded", true, "answer", "")).isDegraded()).isTrue();
    }

    @Test
    void degradedFactoryCarriesTheReason() {
        AssistResult result = AssistResult.degraded("CallNotPermittedException");

        assertThat(result.isDegraded()).isTrue();
        assertThat(result.asResponse())
                .containsEntry("degraded", true)
                .containsEntry("reason", "CallNotPermittedException");
    }
}
