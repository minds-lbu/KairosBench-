package com.erp.llmgateway.infrastructure.metrics;

import com.erp.llmgateway.domain.port.EscalationRecorder;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.stereotype.Component;

/**
 * {@code erp_llm_gateway_cascade_decisions_total{escalated,reason,llm_failed}} — one
 * increment per C3 decision. ε(τ) = escalated="true" / all, per run.
 */
@Component
public class MicrometerEscalationRecorder implements EscalationRecorder {

    private final MeterRegistry registry;

    public MicrometerEscalationRecorder(MeterRegistry registry) { this.registry = registry; }

    @Override
    public void record(boolean escalated, String reason, boolean escalationFailed) {
        Counter.builder("erp_llm_gateway_cascade_decisions")
                .description("C3 decisions, by whether the small model escalated to the LLM.")
                .tag("escalated", String.valueOf(escalated))
                .tag("reason", reason == null ? "none" : reason)
                .tag("llm_failed", String.valueOf(escalationFailed))
                .register(registry)
                .increment();
    }
}
