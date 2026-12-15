package com.erp.iot.application;

import com.erp.iot.domain.model.DeviceId;
import com.erp.iot.domain.model.Reading;
import com.erp.iot.domain.model.Sku;
import com.erp.iot.domain.model.TelemetryEnvelope;
import com.erp.iot.support.Fakes;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;

class IngestTelemetryTest {

    private Fakes.InMemoryLog log;
    private Fakes.RecordingTelemetry publisher;
    private IngestTelemetry ingest;

    @BeforeEach
    void setUp() {
        log = new Fakes.InMemoryLog();
        publisher = new Fakes.RecordingTelemetry();
        ingest = new IngestTelemetry(log, publisher);
    }

    private TelemetryEnvelope envelope(int schema, long seq) {
        return new TelemetryEnvelope(schema, DeviceId.of("shelf-a1"), "sim-1.0.0", Sku.of("SKU-900"),
                seq, "2026-08-01T09:00:00Z", "00-abc-def-01",
                List.of(Reading.of("weight", 700.0, "g")));
    }

    @Test
    void a_valid_envelope_is_accepted_and_published() {
        assertThat(ingest.accept(envelope(1, 1))).isTrue();
        assertThat(publisher.published).hasSize(1);
    }

    @Test
    void a_duplicate_sequence_number_is_dropped_without_republishing() {
        // At-least-once delivery makes this the normal case, not an error case.
        ingest.accept(envelope(1, 7));
        assertThat(ingest.accept(envelope(1, 7))).isFalse();
        assertThat(publisher.published).hasSize(1);
    }

    @Test
    void an_unsupported_schema_version_is_dropped_rather_than_guessed_at() {
        assertThat(ingest.accept(envelope(2, 1))).isFalse();
        assertThat(publisher.published).isEmpty();
    }

    @Test
    void ingest_does_no_business_work_so_the_hot_path_stays_cheap_under_ambient_load() {
        for (long seq = 1; seq <= 100; seq++) ingest.accept(envelope(1, seq));
        assertThat(publisher.published).hasSize(100);
    }
}
