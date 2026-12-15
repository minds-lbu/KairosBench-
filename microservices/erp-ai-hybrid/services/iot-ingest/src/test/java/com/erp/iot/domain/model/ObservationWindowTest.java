package com.erp.iot.domain.model;

import org.junit.jupiter.api.Test;

import java.time.Instant;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class ObservationWindowTest {

    private static final Instant T0 = Instant.parse("2026-08-01T09:00:00Z");

    @Test
    void keeps_only_the_most_recent_observations() {
        ObservationWindow window = new ObservationWindow(3);
        for (double v : new double[]{12.0, 11.9, 11.8, 11.0}) window.observe(v);
        assertThat(window.recent()).containsExactly(11.9, 11.8, 11.0);
    }

    @Test
    void a_new_window_has_no_open_episode() {
        assertThat(new ObservationWindow(4).isOpen()).isFalse();
        assertThat(new ObservationWindow(4).persistedMillis(T0)).isZero();
    }

    @Test
    void the_episode_clock_starts_on_the_first_open_and_does_not_restart() {
        ObservationWindow window = new ObservationWindow(4);
        window.markOpen(T0);
        window.markOpen(T0.plusMillis(5_000));   // still the same episode
        assertThat(window.persistedMillis(T0.plusMillis(8_000))).isEqualTo(8_000);
    }

    @Test
    void clearing_ends_the_episode_so_the_next_one_is_timed_afresh() {
        ObservationWindow window = new ObservationWindow(4);
        window.markOpen(T0);
        window.markClear();
        assertThat(window.isOpen()).isFalse();

        window.markOpen(T0.plusMillis(10_000));
        assertThat(window.persistedMillis(T0.plusMillis(11_000))).isEqualTo(1_000);
    }

    @Test
    void persistence_is_what_separates_a_pick_in_flight_from_real_shrinkage() {
        // A pick clears within the gate-scan window; shrinkage keeps accruing time.
        ObservationWindow window = new ObservationWindow(4);
        window.markOpen(T0);
        assertThat(window.persistedMillis(T0.plusMillis(2_000))).isLessThan(30_000);
        assertThat(window.persistedMillis(T0.plusSeconds(120))).isGreaterThan(30_000);
    }

    @Test
    void rejects_a_window_smaller_than_one() {
        assertThatThrownBy(() -> new ObservationWindow(0))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
