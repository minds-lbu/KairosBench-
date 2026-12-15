package com.erp.iot.domain.model;

/**
 * What Class C1 does when the AI layer cannot answer — the write-path reading of
 * llm-gateway's {@code FailureMode}, and the reason the IoT extension sharpens RQ4.
 *
 * On a read path the contrast is mild: fail_open returns a degraded answer string,
 * fail_closed returns 503. On a write path the same two settings mean:
 *
 *   FAIL_OPEN   — fall back to the C0 rule and write anyway. The ERP stays live, but
 *                 every fallback decision is an *unguided mutation*, and the oracle
 *                 charges for the ones that are wrong.
 *   FAIL_CLOSED — write nothing. No wrong mutations, but the discrepancy stays open
 *                 and belief–truth divergence accumulates for the whole outage.
 *   SHED        — drop the decision under backpressure. Bounds queue growth; the price
 *                 is the decisions never made.
 *
 * So the contrast stops being latency-vs-availability and becomes latency-vs-correctness,
 * with numbers on both sides.
 */
public enum OutagePolicy {
    FAIL_OPEN, FAIL_CLOSED, SHED;

    public static OutagePolicy from(String value) {
        if (value == null) return FAIL_OPEN;
        return switch (value.trim().toLowerCase()) {
            case "fail_closed" -> FAIL_CLOSED;
            case "shed" -> SHED;
            default -> FAIL_OPEN;
        };
    }

    /** True iff an AI outage still permits an ERP write (via the rule fallback). */
    public boolean writesOnOutage() { return this == FAIL_OPEN; }

    /** The resolution to record when the AI layer is unavailable and no rule fallback applies. */
    public String outageReason() {
        return this == SHED ? "shed_under_pressure" : "ai_unavailable";
    }
}
