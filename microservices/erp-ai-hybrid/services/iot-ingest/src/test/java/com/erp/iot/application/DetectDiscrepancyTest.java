package com.erp.iot.application;

import com.erp.iot.domain.model.Calibration;
import com.erp.iot.domain.model.DeviceId;
import com.erp.iot.domain.model.Discrepancy;
import com.erp.iot.domain.model.Quality;
import com.erp.iot.domain.model.Reading;
import com.erp.iot.domain.model.Sku;
import com.erp.iot.domain.model.TelemetryEnvelope;
import com.erp.iot.support.Fakes;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.time.Instant;
import java.util.List;
import java.util.Optional;

import static org.assertj.core.api.Assertions.assertThat;

class DetectDiscrepancyTest {

    private static final double UNIT_MASS = 48.0;
    private static final double TARE = 120.0;
    private static final double FLOOR = 0.4;

    private Fakes.StubBelief belief;
    private Fakes.RecordingDiscrepancies published;
    private Fakes.MutableClock clock;
    private DetectDiscrepancy detect;

    @BeforeEach
    void setUp() {
        belief = new Fakes.StubBelief().with("SKU-900", 12);
        published = new Fakes.RecordingDiscrepancies();
        clock = new Fakes.MutableClock(Instant.parse("2026-08-01T09:00:00Z"));
        detect = new DetectDiscrepancy(belief, new Calibration(UNIT_MASS, TARE), published,
                FLOOR, 4, clock);
    }

    /** Build an envelope whose weight corresponds to {@code units} on the shelf. */
    private TelemetryEnvelope reading(double units, Quality quality, long seq) {
        return new TelemetryEnvelope(1, DeviceId.of("shelf-a1"), "sim-1.0.0", Sku.of("SKU-900"),
                seq, "2026-08-01T09:00:00Z", "00-abc-def-01",
                List.of(new Reading("weight", TARE + units * UNIT_MASS, "g", quality, 9)));
    }

    private Optional<Discrepancy> detect(double units) {
        return detect.detect(reading(units, Quality.OK, 1));
    }

    @Test
    void a_reading_matching_the_books_raises_nothing() {
        assertThat(detect(12.0)).isEmpty();
        assertThat(published.published).isEmpty();
    }

    @Test
    void noise_below_the_detection_floor_raises_nothing() {
        assertThat(detect(12.3)).isEmpty();
        assertThat(detect(11.7)).isEmpty();
    }

    @Test
    void a_divergence_above_the_floor_is_raised_and_published() {
        Optional<Discrepancy> discrepancy = detect(11.0);
        assertThat(discrepancy).isPresent();
        assertThat(discrepancy.get().divergence().deltaUnits()).isEqualTo(-1.0);
        assertThat(published.published).hasSize(1);
    }

    @Test
    void the_detection_floor_sits_below_the_rule_tolerance_so_c0_is_not_a_straw_man() {
        // A divergence between the floor (0.4) and a typical tolerance (0.75) must still
        // be raised — otherwise every discrepancy reaching C0 is already out of tolerance
        // and the rule degenerates into "always adjust".
        assertThat(detect(11.45)).isPresent();
    }

    @Test
    void an_uncalibrated_node_never_drives_a_decision() {
        // Acting on a reading known to be wrong is worse than not acting.
        assertThat(detect.detect(reading(11.0, Quality.UNCALIBRATED, 1))).isEmpty();
        assertThat(detect.detect(reading(11.0, Quality.FAULT, 2))).isEmpty();
    }

    @Test
    void an_unknown_sku_cannot_produce_a_discrepancy() {
        DetectDiscrepancy detector = new DetectDiscrepancy(new Fakes.StubBelief(),
                new Calibration(UNIT_MASS, TARE), published, FLOOR, 4, clock);
        assertThat(detector.detect(reading(11.0, Quality.OK, 1))).isEmpty();
    }

    @Test
    void an_envelope_with_no_weight_stream_is_ignored() {
        TelemetryEnvelope tempOnly = new TelemetryEnvelope(1, DeviceId.of("shelf-a1"), "sim", Sku.of("SKU-900"),
                1, "", "", List.of(Reading.of("temp_c", 6.2, "C")));
        assertThat(detect.detect(tempOnly)).isEmpty();
    }

    @Test
    void the_discrepancy_carries_the_recent_reading_history() {
        detect(12.0);
        detect(11.9);
        Discrepancy discrepancy = detect(11.0).orElseThrow();
        assertThat(discrepancy.recentObservations()).hasSize(3);
        assertThat(discrepancy.recentObservations().get(2)).isEqualTo(11.0);
    }

    @Test
    void persistence_accumulates_while_a_divergence_stays_open() {
        // This is the signal C1 has and C0 does not: a pick in flight clears quickly,
        // shrinkage keeps accruing time.
        assertThat(detect(11.0).orElseThrow().persistedMillis()).isZero();
        clock.advanceMillis(5_000);
        assertThat(detect(11.0).orElseThrow().persistedMillis()).isEqualTo(5_000);
    }

    @Test
    void a_divergence_that_resolves_itself_resets_the_persistence_clock() {
        detect(11.0);
        clock.advanceMillis(3_000);
        detect(12.0);                 // the gate scan landed; belief and truth agree again
        clock.advanceMillis(3_000);
        assertThat(detect(11.0).orElseThrow().persistedMillis()).isZero();
    }

    @Test
    void history_is_bounded_by_the_configured_window() {
        for (int i = 0; i < 10; i++) detect(11.0);
        assertThat(published.published.get(9).recentObservations()).hasSize(4);
    }
}
