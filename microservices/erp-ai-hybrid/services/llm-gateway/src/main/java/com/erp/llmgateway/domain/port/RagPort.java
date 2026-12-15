package com.erp.llmgateway.domain.port;

import com.erp.llmgateway.domain.model.AssistRequest;
import com.erp.llmgateway.domain.model.AssistResult;

/**
 * Outbound port to the RAG pipeline (the only way out to the AI layer). The
 * infrastructure adapter guards the call with a circuit breaker and NEVER
 * throws: on failure/open-breaker it returns a degraded {@link AssistResult}.
 */
public interface RagPort {
    AssistResult query(AssistRequest request);
}
