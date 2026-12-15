package com.erp.llmgateway.domain.port;

import com.erp.llmgateway.domain.model.AssistRequest;

/**
 * Outbound port for the event-driven path (Architecture B): dispatch an assist
 * request onto the queue keyed by its correlation id. The Kafka adapter produces
 * to the assist.requests topic.
 */
public interface AssistQueue {
    void submit(String requestId, AssistRequest request);
}
