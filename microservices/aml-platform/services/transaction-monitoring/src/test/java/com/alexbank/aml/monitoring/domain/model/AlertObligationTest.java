package com.alexbank.aml.monitoring.domain.model;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Nested;
import org.junit.jupiter.api.Test;

import java.time.Duration;
import java.time.Instant;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

/**
 * The obligation ledger's correctness rests on two properties: breaches are
 * counted exactly once, and a late discharge is distinguishable from a met
 * deadline. Both are easy to break and neither would be obvious in a dashboard.
 */
class AlertObligationTest {

    private static final Instant T0 = Instant.parse("2026-01-01T12:00:00Z");
    private static final Duration WINDOW = Duration.ofMinutes(5);

    private static AlertObligation open() {
        return AlertObligation.open(
                AlertId.generate(), TransactionId.generate(), "cust-1", T0, WINDOW);
    }

    @Test
    @DisplayName("deadline is the raise time plus the regulatory window")
    void deadlineIsRaisedAtPlusWindow() {
        assertThat(open().deadline()).isEqualTo(T0.plus(WINDOW));
    }

    @Test
    void windowMustBePositive() {
        assertThatThrownBy(() -> AlertObligation.open(
                AlertId.generate(), TransactionId.generate(), "c", T0, Duration.ZERO))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Nested
    @DisplayName("while undischarged")
    class Undischarged {

        @Test
        void isNotOverdueBeforeTheDeadline() {
            assertThat(open().isOverdue(T0.plusSeconds(299))).isFalse();
        }

        @Test
        void becomesOverdueAfterTheDeadline() {
            assertThat(open().isOverdue(T0.plusSeconds(301))).isTrue();
        }

        @Test
        @DisplayName("exactly at the deadline is not yet a breach")
        void notOverdueExactlyAtDeadline() {
            assertThat(open().isOverdue(T0.plus(WINDOW))).isFalse();
        }

        @Test
        void reportsHowFarPastTheDeadlineItIs() {
            assertThat(open().overdueBy(T0.plusSeconds(360)))
                    .isEqualTo(Duration.ofSeconds(60));
        }
    }

    @Nested
    @DisplayName("discharge")
    class Discharge {

        @Test
        void withinTheWindowIsNotLate() {
            AlertObligation o = open();
            o.discharge(T0.plusSeconds(120));

            assertThat(o.isDischarged()).isTrue();
            assertThat(o.wasDischargedLate()).isFalse();
            assertThat(o.timeToDischarge()).contains(Duration.ofSeconds(120));
        }

        @Test
        @DisplayName("after the deadline still counts as a miss")
        void afterTheDeadlineIsLate() {
            AlertObligation o = open();
            o.discharge(T0.plusSeconds(600));

            assertThat(o.isDischarged()).isTrue();
            assertThat(o.wasDischargedLate()).isTrue();
        }

        @Test
        @DisplayName("a discharged obligation is never overdue")
        void dischargedIsNotOverdue() {
            AlertObligation o = open();
            o.discharge(T0.plusSeconds(600));

            assertThat(o.isOverdue(T0.plusSeconds(900))).isFalse();
            assertThat(o.overdueBy(T0.plusSeconds(900))).isEqualTo(Duration.ZERO);
        }

        @Test
        @DisplayName("redelivery keeps the first timestamp — Kafka is at-least-once")
        void isIdempotentAndKeepsTheFirstTimestamp() {
            AlertObligation o = open();
            o.discharge(T0.plusSeconds(60));
            o.discharge(T0.plusSeconds(240));

            assertThat(o.dischargedAt()).isEqualTo(T0.plusSeconds(60));
            assertThat(o.timeToDischarge()).contains(Duration.ofSeconds(60));
        }
    }

    @Nested
    @DisplayName("breach recording")
    class BreachRecording {

        @Test
        @DisplayName("is idempotent, so a breach is counted once regardless of sweep count")
        void isIdempotent() {
            AlertObligation o = open();
            o.recordBreach(T0.plusSeconds(310));
            o.recordBreach(T0.plusSeconds(320));

            assertThat(o.breachRecordedAt()).isEqualTo(T0.plusSeconds(310));
        }

        @Test
        void startsUnrecorded() {
            assertThat(open().isBreachRecorded()).isFalse();
        }

        @Test
        @DisplayName("a late discharge after a recorded breach does not erase the breach")
        void lateDischargeDoesNotUndoTheBreach() {
            AlertObligation o = open();
            o.recordBreach(T0.plusSeconds(310));
            o.discharge(T0.plusSeconds(400));

            assertThat(o.isBreachRecorded()).isTrue();
            assertThat(o.wasDischargedLate()).isTrue();
        }
    }
}
