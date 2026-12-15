package com.erp.llmgateway.domain.port;

/**
 * Records each C3 decision: whether it escalated, why, and whether the LLM tier then
 * failed. The escalation rate ε(τ) — the cascade's headline measurement — is the ratio
 * of these counts (docs/design/metrics-addendum.md).
 */
@FunctionalInterface
public interface EscalationRecorder {
    void record(boolean escalated, String reason, boolean escalationFailed);

    EscalationRecorder NOOP = (escalated, reason, failed) -> { };
}
