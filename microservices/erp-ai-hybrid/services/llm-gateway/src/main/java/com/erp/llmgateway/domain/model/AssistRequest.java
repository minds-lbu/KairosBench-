package com.erp.llmgateway.domain.model;

import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * A request to the AI layer through the single choke point. Wraps the caller
 * payload (query + optional mode, e.g. "extract" for Class A') so arbitrary
 * fields pass through unchanged to the RAG pipeline — sync and async share it.
 */
public record AssistRequest(Map<String, Object> payload) {

    // NOT Map.copyOf: the web adapter passes the caller's @RequestBody map in verbatim, so
    // a JSON null anywhere in it would throw HERE — before the RAG call, and therefore
    // outside the circuit breaker, surfacing as a 500 instead of a degraded result the
    // failure-mode policy can reason about. Mirrors AssistResult; see the note there.
    public AssistRequest {
        payload = payload == null ? Map.of() : Collections.unmodifiableMap(new LinkedHashMap<>(payload));
    }

    public static AssistRequest of(Map<String, Object> body) { return new AssistRequest(body); }

    /** Absent or null both read as empty — String.valueOf(null) would send the LLM the
     *  literal string "null" as the question. */
    public String query() {
        Object q = payload.get("query");
        return q == null ? "" : String.valueOf(q);
    }

    public String mode() { Object m = payload.get("mode"); return m == null ? null : String.valueOf(m); }

    /** The caller's request class, if it declared one (iot-ingest does; A' and B do not). */
    public String requestClass() {
        Object rc = payload.get("request_class");
        return rc == null ? null : String.valueOf(rc);
    }

    /**
     * The C3 escalation of this request: the same question and context, in rag-service's
     * {@code escalate} mode, with the small model's belief attached for the agent to use.
     */
    public AssistRequest escalation(Map<String, Object> belief) {
        Map<String, Object> m = new LinkedHashMap<>(payload);
        m.put("mode", "escalate");
        m.put("belief", belief);
        return new AssistRequest(m);
    }

    /** The payload plus a correlation id (used when dispatching to the async queue). */
    public Map<String, Object> withRequestId(String requestId) {
        Map<String, Object> m = new LinkedHashMap<>(payload);
        m.put("requestId", requestId);
        return m;
    }
}
