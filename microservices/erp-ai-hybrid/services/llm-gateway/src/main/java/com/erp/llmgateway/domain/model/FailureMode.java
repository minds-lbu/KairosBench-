package com.erp.llmgateway.domain.model;

/**
 * The AI failure-semantics boundary — the independent variable in Benchmark 5.
 *
 *   FAIL_OPEN   → degrade gracefully: return the degraded result with HTTP 200.
 *   FAIL_CLOSED → propagate the failure: the caller sees HTTP 503.
 *
 * The contrast between the two modes is the finding; this policy decides, for a
 * given result, whether the failure should propagate.
 */
public enum FailureMode {
    FAIL_OPEN, FAIL_CLOSED;

    public static FailureMode from(String value) {
        return "fail_closed".equalsIgnoreCase(value) ? FAIL_CLOSED : FAIL_OPEN;
    }

    /** True iff a degraded result should surface as a hard failure to the caller. */
    public boolean propagates(AssistResult result) {
        return this == FAIL_CLOSED && result.isDegraded();
    }
}
