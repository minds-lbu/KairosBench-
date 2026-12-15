package com.erp.order.domain.port;

import java.util.Map;
import java.util.Optional;

/**
 * Outbound port to the AI layer via the llm-gateway (the single AI choke point)
 * for Class A' natural-language order lookup. The domain asks only for an
 * extracted order id + a human answer; it never talks to rag/mock-llm directly.
 */
public interface OrderInfoExtractionPort {

    record Extraction(Optional<Long> orderId, String answer, Map<String, Object> raw) {}

    Extraction extractOrderId(String query);
}
