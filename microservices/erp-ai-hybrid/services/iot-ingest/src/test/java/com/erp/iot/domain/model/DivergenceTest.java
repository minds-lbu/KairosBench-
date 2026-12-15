package com.erp.iot.domain.model;

import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;

class DivergenceTest {

    private static final Sku SKU = Sku.of("SKU-900");

    @Test
    void missing_stock_produces_a_negative_delta() {
        assertThat(new Divergence(SKU, 12, 11.0).deltaUnits()).isEqualTo(-1.0);
    }

    @Test
    void surplus_stock_produces_a_positive_delta() {
        assertThat(new Divergence(SKU, 12, 13.0).deltaUnits()).isEqualTo(1.0);
    }

    @Test
    void magnitude_is_direction_agnostic_because_both_directions_need_a_decision() {
        assertThat(new Divergence(SKU, 12, 11.0).magnitudeUnits()).isEqualTo(1.0);
        assertThat(new Divergence(SKU, 12, 13.0).magnitudeUnits()).isEqualTo(1.0);
    }

    @Test
    void a_divergence_at_exactly_the_tolerance_is_still_within_it() {
        assertThat(new Divergence(SKU, 12, 11.5).withinTolerance(0.5)).isTrue();
        assertThat(new Divergence(SKU, 12, 11.49).withinTolerance(0.5)).isFalse();
    }

    @Test
    void the_corrected_figure_rounds_to_the_nearest_whole_unit() {
        assertThat(new Divergence(SKU, 12, 10.8).correctedUnits()).isEqualTo(11);
        assertThat(new Divergence(SKU, 12, 10.2).correctedUnits()).isEqualTo(10);
    }

    @Test
    void a_correction_can_never_drive_stock_negative() {
        assertThat(new Divergence(SKU, 2, -1.4).correctedUnits()).isZero();
    }
}
