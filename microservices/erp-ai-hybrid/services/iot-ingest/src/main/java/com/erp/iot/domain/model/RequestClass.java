package com.erp.iot.domain.model;

import java.util.Locale;

/**
 * The actuation-path request classes — the write-path twin of A/A′.
 *
 *   C0 — telemetry discrepancy resolved by a deterministic rule; no AI.
 *   C1 — same input, same achievable outcome, resolved by a RAG decision.
 *   C2 — same input, resolved by the small multimodal model (perception-service).
 *   C3 — C2, escalating to the C1 path only when the small model is unsure or its
 *        sensors disagree (docs/design/multimodal-agents.md).
 *
 * All four go through llm-gateway (invariant #2) except C0, which uses no AI at all; the
 * gateway routes by this class. None is ever compared against Class A, A′ or B: those are
 * user-initiated reads, these are machine-initiated writes.
 */
public enum RequestClass {
    C0, C1, C2, C3;

    /** Unrecognised values keep the original default, C1. */
    public static RequestClass from(String value) {
        String v = value == null ? "" : value.trim().toUpperCase(Locale.ROOT);
        for (RequestClass rc : values()) {
            if (rc.name().equals(v)) return rc;
        }
        return C1;
    }

    public boolean usesAi() { return this != C0; }

    /**
     * Whether the decision request carries structured context. C1 does not: every
     * collected C1 number was measured against a body without it, so C1 stays
     * byte-identical on the wire.
     */
    public boolean sendsContext() { return this == C2 || this == C3; }
}
