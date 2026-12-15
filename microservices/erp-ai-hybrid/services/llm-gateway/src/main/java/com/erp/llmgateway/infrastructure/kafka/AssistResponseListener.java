package com.erp.llmgateway.infrastructure.kafka;

import com.erp.llmgateway.application.AssistService;
import com.erp.llmgateway.domain.model.AssistResult;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;

import java.util.Map;

/**
 * Inbound Kafka adapter: consumes assist.responses (produced by rag-worker) and
 * completes the matching pending result so the caller's poll can return it.
 */
@Component
public class AssistResponseListener {

    public static final String RESPONSE_TOPIC = "assist.responses";

    private final AssistService assist;
    private final ObjectMapper mapper;

    public AssistResponseListener(AssistService assist, ObjectMapper mapper) {
        this.assist = assist;
        this.mapper = mapper;
    }

    @KafkaListener(topics = RESPONSE_TOPIC)
    public void onResponse(String payload) throws Exception {
        Map<?, ?> map = mapper.readValue(payload, Map.class);
        Object id = map.get("requestId");
        if (id != null) assist.complete(String.valueOf(id), AssistResult.fromRag(map));
    }
}
