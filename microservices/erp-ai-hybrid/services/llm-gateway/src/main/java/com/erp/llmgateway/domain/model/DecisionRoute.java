package com.erp.llmgateway.domain.model;

import java.util.Locale;

/**
 * Where a request goes behind the single AI choke point (invariant #2).
 *
 *   RAG        — every class that existed before (A′, B, C1): unchanged.
 *   PERCEPTION — Class C2: the small multimodal model in perception-service.
 *   CASCADE    — Class C3: perception first; the LLM only when it asks to escalate.
 *
 * Decided by {@code request_class} alone, per request — so arms can run side by side on
 * disjoint SKU partitions, and switching arms never restarts the gateway.
 */
public enum DecisionRoute {
    RAG, PERCEPTION, CASCADE;

    public static DecisionRoute of(AssistRequest request) {
        String rc = request.requestClass();
        if (rc == null) return RAG;
        return switch (rc.trim().toUpperCase(Locale.ROOT)) {
            case "C2" -> PERCEPTION;
            case "C3" -> CASCADE;
            default -> RAG;
        };
    }
}
