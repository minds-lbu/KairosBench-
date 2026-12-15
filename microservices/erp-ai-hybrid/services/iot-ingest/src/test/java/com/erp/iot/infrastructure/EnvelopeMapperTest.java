package com.erp.iot.infrastructure;

import com.erp.iot.domain.model.Quality;
import com.erp.iot.domain.model.TelemetryEnvelope;
import org.junit.jupiter.api.Test;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class EnvelopeMapperTest {

    private Map<String, Object> wire() {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schema_version", 1);
        body.put("device_id", "shelf-a1");
        body.put("fw_version", "sim-1.0.0");
        body.put("sku", "SKU-900");
        body.put("seq", 10432);
        body.put("sent_at", "2026-08-01T09:14:22.481Z");
        body.put("traceparent", "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01");
        body.put("readings", List.of(Map.of("stream", "weight", "value", 812.4,
                "unit", "g", "quality", "ok", "samples", 9)));
        return body;
    }

    @Test
    void parses_a_protocol_v1_envelope() {
        TelemetryEnvelope envelope = EnvelopeMapper.fromMap(wire());
        assertThat(envelope.isSupported()).isTrue();
        assertThat(envelope.deviceId().value()).isEqualTo("shelf-a1");
        assertThat(envelope.sku().value()).isEqualTo("SKU-900");
        assertThat(envelope.seq()).isEqualTo(10432);
        assertThat(envelope.reading("weight")).isPresent();
        assertThat(envelope.reading("weight").orElseThrow().value()).isEqualTo(812.4);
    }

    @Test
    void an_unknown_schema_version_survives_parsing_but_is_not_supported() {
        // It must reach the use case to be counted as dropped, not vanish at the edge.
        Map<String, Object> body = wire();
        body.put("schema_version", 99);
        assertThat(EnvelopeMapper.fromMap(body).isSupported()).isFalse();
    }

    @Test
    void a_reading_marked_uncalibrated_keeps_that_quality_through_the_boundary() {
        Map<String, Object> body = wire();
        body.put("readings", List.of(Map.of("stream", "weight", "value", 812.4,
                "unit", "g", "quality", "uncalibrated", "samples", 9)));
        assertThat(EnvelopeMapper.fromMap(body).reading("weight").orElseThrow().quality())
                .isEqualTo(Quality.UNCALIBRATED);
    }

    @Test
    void an_unrecognised_quality_string_is_treated_as_a_fault_not_as_ok() {
        Map<String, Object> body = wire();
        body.put("readings", List.of(Map.of("stream", "weight", "value", 1.0, "quality", "weird")));
        assertThat(EnvelopeMapper.fromMap(body).reading("weight").orElseThrow().quality())
                .isEqualTo(Quality.FAULT);
    }

    @Test
    void an_envelope_without_a_device_id_is_rejected_at_the_boundary() {
        Map<String, Object> body = wire();
        body.put("device_id", "");
        assertThatThrownBy(() -> EnvelopeMapper.fromMap(body))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void missing_optional_fields_do_not_break_parsing() {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schema_version", 1);
        body.put("device_id", "shelf-a1");
        TelemetryEnvelope envelope = EnvelopeMapper.fromMap(body);
        assertThat(envelope.readings()).isEmpty();
        assertThat(envelope.sku()).isNull();
        assertThat(envelope.seq()).isZero();
    }

    @Test
    void round_trips_through_the_kafka_shape_without_losing_the_trace_context() {
        TelemetryEnvelope original = EnvelopeMapper.fromMap(wire());
        TelemetryEnvelope restored = EnvelopeMapper.fromMap(EnvelopeMapper.toMap(original));
        assertThat(restored.traceparent()).isEqualTo(original.traceparent());
        assertThat(restored.seq()).isEqualTo(original.seq());
        assertThat(restored.reading("weight").orElseThrow().value())
                .isEqualTo(original.reading("weight").orElseThrow().value());
    }
}
