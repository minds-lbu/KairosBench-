package com.erp.llmgateway.domain.model;

import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * The outcome of an assist call. Carries the typed {@code degraded} flag the
 * failure-mode policy reasons over, plus the full response body so the exact
 * wire shape (answer, sources, extracted) is preserved for callers.
 */
public record AssistResult(boolean degraded, Map<String, Object> body) {

    // NOT Map.copyOf: that rejects null values, and the RAG pipeline legitimately sends
    // them — on the sync path no correlation id is supplied, so every healthy Class B
    // response carries "requestId": null. Copying through a LinkedHashMap keeps the
    // defensive copy and the wire order while tolerating nulls anywhere in the body.
    public AssistResult {
        body = body == null ? Map.of() : Collections.unmodifiableMap(new LinkedHashMap<>(body));
    }

    /** Build from a raw RAG response; {@code degraded} is read from the payload. */
    public static AssistResult fromRag(Map<?, ?> raw) {
        Map<String, Object> copy = new LinkedHashMap<>();
        raw.forEach((k, v) -> copy.put(String.valueOf(k), v));
        return new AssistResult(Boolean.TRUE.equals(raw.get("degraded")), copy);
    }

    /** The degraded fallback returned when the AI layer is unavailable / the breaker is open. */
    public static AssistResult degraded(String reason) {
        Map<String, Object> b = new LinkedHashMap<>();
        b.put("degraded", true);
        b.put("reason", reason);
        b.put("answer", "");
        b.put("sources", List.of());
        return new AssistResult(true, b);
    }

    public boolean isDegraded() { return degraded; }

    /** perception-service sets {@code escalate} when it is unsure or its sensors disagree. */
    public boolean wantsEscalation() { return Boolean.TRUE.equals(body.get("escalate")); }

    public String escalationReason() {
        Object r = body.get("reason");
        return r == null ? null : String.valueOf(r);
    }

    /** The same result with extra provenance fields merged into the body. */
    public AssistResult annotated(Map<String, Object> extra) {
        Map<String, Object> b = new LinkedHashMap<>(body);
        b.putAll(extra);
        return new AssistResult(degraded, b);
    }

    public Map<String, Object> asResponse() { return body; }
}
