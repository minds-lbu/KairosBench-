package com.erp.iot.infrastructure.kafka;

import com.erp.iot.domain.model.Discrepancy;
import com.erp.iot.domain.model.RequestClass;
import com.erp.iot.domain.model.Resolution;
import com.erp.iot.domain.model.TelemetryEnvelope;
import com.erp.iot.domain.port.DiscrepancyPublisher;
import com.erp.iot.domain.port.ResolutionPublisher;
import com.erp.iot.domain.port.TelemetryPublisher;
import com.erp.iot.infrastructure.EnvelopeMapper;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.stereotype.Component;

import java.util.LinkedHashMap;
import java.util.Map;

/**
 * Kafka adapters for the three outbound topics. Topic names continue the existing
 * assist.requests / assist.responses convention.
 *
 * Trace context crosses the broker via the Java agent's Kafka instrumentation, which
 * makes the consumer a child of the producer — matching the hand-rolled propagation in
 * ai/rag-worker so the whole Class-C path stays one connected trace.
 */
@Component
public class KafkaPublishers implements TelemetryPublisher, DiscrepancyPublisher, ResolutionPublisher {

    public static final String TELEMETRY_TOPIC = "telemetry.raw";
    public static final String DISCREPANCY_TOPIC = "telemetry.discrepancy";
    public static final String RESULTS_TOPIC = "actuation.results";

    private final KafkaTemplate<String, String> kafka;
    private final ObjectMapper mapper;

    public KafkaPublishers(KafkaTemplate<String, String> kafka, ObjectMapper mapper) {
        this.kafka = kafka;
        this.mapper = mapper;
    }

    @Override
    public void publishRaw(TelemetryEnvelope envelope) {
        send(TELEMETRY_TOPIC, envelope.deviceId().value(), EnvelopeMapper.toMap(envelope));
    }

    @Override
    public void publish(Discrepancy discrepancy) {
        send(DISCREPANCY_TOPIC, discrepancy.sku().value(), DiscrepancyCodec.toMap(discrepancy));
    }

    @Override
    public void publish(Discrepancy discrepancy, Resolution resolution, RequestClass requestClass) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("discrepancyId", discrepancy.id());
        body.put("sku", discrepancy.sku().value());
        body.put("deviceId", discrepancy.deviceId() == null ? null : discrepancy.deviceId().value());
        body.put("action", resolution.action().name());
        body.put("source", resolution.source().name());
        body.put("rationale", resolution.rationale());
        body.put("degraded", resolution.degraded());
        body.put("requestClass", requestClass.name());
        body.put("deltaUnits", discrepancy.divergence().deltaUnits());
        body.put("correctedUnits", discrepancy.divergence().correctedUnits());
        body.put("persistedMillis", discrepancy.persistedMillis());
        send(RESULTS_TOPIC, discrepancy.sku().value(), body);
    }

    private void send(String topic, String key, Map<String, Object> body) {
        try {
            kafka.send(topic, key, mapper.writeValueAsString(body));
        } catch (Exception e) {
            throw new IllegalStateException("failed to publish to " + topic, e);
        }
    }
}
