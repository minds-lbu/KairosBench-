package com.erp.iot.infrastructure.kafka;

import com.erp.iot.application.DetectDiscrepancy;
import com.erp.iot.application.ResolveDiscrepancy;
import com.erp.iot.infrastructure.EnvelopeMapper;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;

import java.util.Map;

/**
 * Inbound Kafka adapters for stages 2 and 3. Thin: parse, delegate, log.
 *
 * Splitting detection from resolution across a topic is what makes the queue between
 * them observable — the unresolved-backlog metric (RQ4) is this topic's consumer lag,
 * and under fail_closed it is exactly what grows during an AI outage.
 */
@Component
public class IotListeners {

    private static final Logger log = LoggerFactory.getLogger(IotListeners.class);
    private static final TypeReference<Map<String, Object>> MAP = new TypeReference<>() {};

    private final DetectDiscrepancy detect;
    private final ResolveDiscrepancy resolve;
    private final ObjectMapper mapper;

    public IotListeners(DetectDiscrepancy detect, ResolveDiscrepancy resolve, ObjectMapper mapper) {
        this.detect = detect;
        this.resolve = resolve;
        this.mapper = mapper;
    }

    @KafkaListener(topics = KafkaPublishers.TELEMETRY_TOPIC, groupId = "iot-detect")
    public void onTelemetry(String payload) {
        try {
            detect.detect(EnvelopeMapper.fromMap(mapper.readValue(payload, MAP)));
        } catch (Exception e) {
            log.warn("dropping malformed telemetry: {}", e.toString());
        }
    }

    @KafkaListener(topics = KafkaPublishers.DISCREPANCY_TOPIC, groupId = "iot-resolve")
    public void onDiscrepancy(String payload) {
        try {
            resolve.resolve(DiscrepancyCodec.fromMap(mapper.readValue(payload, MAP)));
        } catch (Exception e) {
            log.warn("dropping malformed discrepancy: {}", e.toString());
        }
    }
}
