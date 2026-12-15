package com.erp.llmgateway.infrastructure.kafka;

import com.erp.llmgateway.domain.model.AssistRequest;
import com.erp.llmgateway.domain.port.AssistQueue;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.stereotype.Component;

/** Kafka adapter for {@link AssistQueue}: produces to the assist.requests topic. */
@Component
public class KafkaAssistQueue implements AssistQueue {

    public static final String REQUEST_TOPIC = "assist.requests";

    private final KafkaTemplate<String, String> kafka;
    private final ObjectMapper mapper;

    public KafkaAssistQueue(KafkaTemplate<String, String> kafka, ObjectMapper mapper) {
        this.kafka = kafka;
        this.mapper = mapper;
    }

    @Override
    public void submit(String requestId, AssistRequest request) {
        try {
            kafka.send(REQUEST_TOPIC, requestId, mapper.writeValueAsString(request.withRequestId(requestId)));
        } catch (Exception e) {
            throw new RuntimeException("failed to enqueue assist request", e);
        }
    }
}
