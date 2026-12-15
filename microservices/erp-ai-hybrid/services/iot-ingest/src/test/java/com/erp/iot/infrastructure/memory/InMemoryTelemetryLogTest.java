package com.erp.iot.infrastructure.memory;

import com.erp.iot.domain.model.DeviceId;
import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;

class InMemoryTelemetryLogTest {

    private static final DeviceId SHELF = new DeviceId("shelf-a1");

    @Test
    void the_first_sighting_is_new_and_a_replay_is_not() {
        InMemoryTelemetryLog log = new InMemoryTelemetryLog(8);
        assertThat(log.recordIfNew(SHELF, 1)).isTrue();
        assertThat(log.recordIfNew(SHELF, 1)).isFalse();
    }

    @Test
    void a_gap_inside_the_window_is_tracked_sequence_by_sequence() {
        InMemoryTelemetryLog log = new InMemoryTelemetryLog(8);
        log.recordIfNew(SHELF, 1);
        log.recordIfNew(SHELF, 5);
        assertThat(log.missingCount()).isEqualTo(3);      // 2, 3, 4
    }

    @Test
    void a_late_arrival_settles_the_sequence_it_was_missing() {
        InMemoryTelemetryLog log = new InMemoryTelemetryLog(8);
        log.recordIfNew(SHELF, 1);
        log.recordIfNew(SHELF, 5);
        log.recordIfNew(SHELF, 3);
        assertThat(log.missingCount()).isEqualTo(2);      // 2 and 4 remain
    }

    /**
     * The bug this pins: a jump was filled in one sequence number at a time, so the work
     * and the memory were both proportional to the size of the gap. Two producers using
     * different sequence spaces for one device (the simulator counts from 1, the API
     * suite sends {@code Date.now() % 2e9}) opened a gap of ~1.8 billion and the service
     * boxed a Long per step until the heap was gone — twice, in a live stack.
     * <p>
     * The loss is still reported in full; it is just counted rather than enumerated.
     */
    @Test
    void a_jump_far_beyond_the_window_is_counted_not_enumerated() {
        InMemoryTelemetryLog log = new InMemoryTelemetryLog(8);
        log.recordIfNew(SHELF, 1);
        log.recordIfNew(SHELF, 1_800_000_000L);

        assertThat(log.missingCount()).isEqualTo(1_799_999_998L);
        assertThat(log.trackedGapCount()).isLessThanOrEqualTo(8);
    }

    @Test
    void repeated_gaps_never_grow_the_tracked_set_past_the_window() {
        InMemoryTelemetryLog log = new InMemoryTelemetryLog(8);
        long seq = 1;
        for (int i = 0; i < 200; i++) {
            log.recordIfNew(SHELF, seq);
            seq += 4;                                     // leaves 3 behind every time
        }
        assertThat(log.trackedGapCount()).isLessThanOrEqualTo(8);
        assertThat(log.missingCount()).isEqualTo(199 * 3);
    }

    @Test
    void each_device_keeps_its_own_sequence_space() {
        InMemoryTelemetryLog log = new InMemoryTelemetryLog(8);
        log.recordIfNew(SHELF, 7);
        assertThat(log.recordIfNew(new DeviceId("shelf-b2"), 7)).isTrue();
        assertThat(log.missingCount()).isZero();
    }
}
