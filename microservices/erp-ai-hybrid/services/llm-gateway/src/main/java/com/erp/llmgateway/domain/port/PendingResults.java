package com.erp.llmgateway.domain.port;

import com.erp.llmgateway.domain.model.AssistResult;

import java.util.Optional;

/**
 * Outbound port storing async results until the caller polls for them. Keyed by
 * correlation id; completed by the assist.responses consumer.
 */
public interface PendingResults {
    void complete(String requestId, AssistResult result);
    Optional<AssistResult> find(String requestId);
}
