package com.erp.llmgateway.domain.model;

import org.junit.jupiter.api.Test;

import java.util.HashMap;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatCode;

/**
 * The assist payload logic the Kafka producer relies on: extracting query/mode
 * and embedding the correlation id while preserving all other fields.
 */
class AssistRequestTest {

    @Test
    void exposesQueryAndMode() {
        AssistRequest r = AssistRequest.of(Map.of("query", "status of order 1?", "mode", "extract"));
        assertThat(r.query()).isEqualTo("status of order 1?");
        assertThat(r.mode()).isEqualTo("extract");
    }

    @Test
    void modeIsNullWhenAbsent() {
        assertThat(AssistRequest.of(Map.of("query", "hi")).mode()).isNull();
    }

    /**
     * A JSON null in the caller body must not blow up the choke point. The web adapter
     * hands the raw @RequestBody map straight in, so {@code {"query":"x","mode":null}}
     * reaches the record verbatim — and an exception here escapes the circuit breaker
     * entirely (it is thrown before the RAG call), surfacing as a 500 rather than a
     * degraded result the failure-mode policy can reason about.
     */
    @Test
    void toleratesNullValuesInTheCallerBody() {
        Map<String, Object> body = new HashMap<>();
        body.put("query", "return policy?");
        body.put("mode", null);

        assertThatCode(() -> AssistRequest.of(body)).doesNotThrowAnyException();
        assertThat(AssistRequest.of(body).mode()).isNull();
        assertThat(AssistRequest.of(body).query()).isEqualTo("return policy?");
    }

    /** A null query is absent, not the four-character string "null" — that would be
     *  silently sent to the LLM as the question. */
    @Test
    void nullQueryReadsAsEmptyNotTheStringNull() {
        Map<String, Object> body = new HashMap<>();
        body.put("query", null);

        assertThat(AssistRequest.of(body).query()).isEmpty();
    }

    @Test
    void nullPayloadIsTreatedAsEmpty() {
        assertThat(AssistRequest.of(null).query()).isEmpty();
        assertThat(AssistRequest.of(null).mode()).isNull();
    }

    @Test
    void withRequestIdEmbedsIdAndPreservesFields() {
        Map<String, Object> payload = AssistRequest.of(Map.of("query", "return policy?", "mode", "answer"))
                .withRequestId("req-1");
        assertThat(payload)
                .containsEntry("requestId", "req-1")
                .containsEntry("query", "return policy?")
                .containsEntry("mode", "answer");
    }
}
