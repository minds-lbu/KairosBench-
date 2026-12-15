package com.erp.order.infrastructure.client;

import com.erp.order.domain.port.OrderInfoExtractionPort;
import org.springframework.web.client.RestClient;

import java.util.Map;
import java.util.Optional;

/**
 * ACL adapter to the AI layer via the llm-gateway (single AI choke point) for
 * Class A' extraction. Calls POST /v1/assist with mode=extract and reads the
 * extracted order id from the response; never contacts rag/mock-llm directly.
 */
public class LlmGatewayExtractionAdapter implements OrderInfoExtractionPort {

    private final RestClient client;

    public LlmGatewayExtractionAdapter(RestClient client) { this.client = client; }

    @Override
    @SuppressWarnings("unchecked")
    public Extraction extractOrderId(String query) {
        Map<String, Object> resp = client.post().uri("/v1/assist")
                .body(Map.of("query", query, "mode", "extract"))
                .retrieve().body(Map.class);

        String answer = resp == null ? "" : String.valueOf(resp.get("answer"));
        Object extracted = resp == null ? null : resp.get("extracted");
        if (extracted instanceof Map<?, ?> ex && ex.get("orderId") != null) {
            long orderId = Long.parseLong(String.valueOf(ex.get("orderId")));
            return new Extraction(Optional.of(orderId), answer, (Map<String, Object>) resp);
        }
        return new Extraction(Optional.empty(), answer,
                resp == null ? Map.of() : (Map<String, Object>) resp);
    }
}
