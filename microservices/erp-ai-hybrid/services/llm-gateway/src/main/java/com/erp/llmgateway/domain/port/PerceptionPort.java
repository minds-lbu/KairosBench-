package com.erp.llmgateway.domain.port;

import com.erp.llmgateway.domain.model.AssistRequest;
import com.erp.llmgateway.domain.model.AssistResult;

/**
 * Outbound port to perception-service (Class C2, and C3's first stage). Like
 * {@link RagPort}, the adapter guards the call with its own circuit breaker and NEVER
 * throws: on failure it returns a degraded result and the FailureMode decides.
 */
@FunctionalInterface
public interface PerceptionPort {
    AssistResult decide(AssistRequest request);
}
