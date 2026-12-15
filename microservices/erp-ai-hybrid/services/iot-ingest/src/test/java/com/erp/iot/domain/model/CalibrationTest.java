package com.erp.iot.domain.model;

import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class CalibrationTest {

    private final Calibration calibration = new Calibration(48.0, 120.0);

    @Test
    void converts_shelf_weight_into_a_unit_count() {
        assertThat(calibration.unitsFrom(120.0 + 10 * 48.0)).isEqualTo(10.0);
    }

    @Test
    void an_empty_shelf_reads_as_zero_units() {
        assertThat(calibration.unitsFrom(120.0)).isEqualTo(0.0);
    }

    @Test
    void keeps_the_fractional_part_because_that_is_the_signal_under_study() {
        // Half a unit light: rounding here would delete the phenomenon the tolerance
        // decision exists to reason about.
        assertThat(calibration.unitsFrom(120.0 + 9.5 * 48.0)).isEqualTo(9.5);
    }

    @Test
    void rejects_a_non_positive_unit_mass() {
        assertThatThrownBy(() -> new Calibration(0.0, 120.0))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
