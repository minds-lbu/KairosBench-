package com.erp.inventory.domain.service;

import com.erp.inventory.domain.model.Celsius;
import com.erp.inventory.domain.model.ColdChainPolicy;
import com.erp.inventory.domain.model.DegreeMinutes;
import com.erp.inventory.domain.model.ExposureAssessment;
import com.erp.inventory.domain.model.TemperatureReading;
import org.junit.jupiter.api.Test;

import java.time.Duration;
import java.time.Instant;
import java.util.List;

import static org.assertj.core.api.Assertions.*;

/**
 * Cold-chain exposure — the <b>second decision shape</b> the research needs
 * (docs/iot/hardware.md §1): cumulative exposure over a rolling window, not an
 * instantaneous threshold.
 *
 * <p>This is the cold-chain analogue of the pick-in-flight case that separates C0
 * from C1. A door opening puts a probe above the limit for two minutes; an
 * instantaneous rule cannot tell that from a failed compressor, and only the
 * integral over the window can.
 */
class ColdChainMonitorTest {

    private static final Instant T0 = Instant.parse("2026-08-02T10:00:00Z");
    private static final Celsius LIMIT = Celsius.of("8");

    /** limit 8 °C, budget 60 degree-minutes, rolling 1-hour window */
    private ColdChainMonitor monitor() {
        return new ColdChainMonitor(new ColdChainPolicy(LIMIT, DegreeMinutes.of("60"), Duration.ofHours(1)));
    }

    private static TemperatureReading at(int minutes, String celsius) {
        return new TemperatureReading(T0.plusSeconds(minutes * 60L), Celsius.of(celsius));
    }

    private static Instant after(int minutes) { return T0.plusSeconds(minutes * 60L); }

    // ---- accumulation ---------------------------------------------------

    @Test
    void readingsWithinTheLimitAccumulateNoExposure() {
        ExposureAssessment a = monitor().assess(List.of(at(0, "4"), at(30, "6"), at(50, "8")), after(50));
        assertThat(a.accumulated()).isEqualTo(DegreeMinutes.ZERO);
        assertThat(a.withinBudget()).isTrue();
    }

    @Test
    void aSustainedExcursionAccumulatesDegreeMinutes() {
        // 2 °C above the limit for 30 minutes = 60 degree-minutes
        ExposureAssessment a = monitor().assess(List.of(at(0, "10"), at(30, "10")), after(30));
        assertThat(a.accumulated()).isEqualTo(DegreeMinutes.of("60"));
    }

    @Test
    void exposureIsIntegratedAsATrapezoidBetweenReadings() {
        // 8 → 12 → 8 over four minutes: two triangles of 4 degree-minutes each
        ExposureAssessment a = monitor().assess(List.of(at(0, "8"), at(2, "12"), at(4, "8")), after(4));
        assertThat(a.accumulated()).isEqualTo(DegreeMinutes.of("8"));
    }

    /** The decision shape C0 structurally cannot express. */
    @Test
    void aBriefSpikeStaysWithinBudgetEvenThoughAnInstantaneousRuleWouldFire() {
        List<TemperatureReading> doorOpening = List.of(at(0, "8"), at(2, "12"), at(4, "8"));
        ExposureAssessment a = monitor().assess(doorOpening, after(4));

        assertThat(doorOpening).anyMatch(r -> r.temperature().isAbove(LIMIT));   // C0 alarms
        assertThat(a.withinBudget()).isTrue();                                   // C1 does not
    }

    @Test
    void aFailedCompressorBreachesTheBudget() {
        // 4 °C above the limit for 40 minutes = 160 degree-minutes, well past 60
        ExposureAssessment a = monitor().assess(List.of(at(0, "12"), at(40, "12")), after(40));
        assertThat(a.accumulated()).isEqualTo(DegreeMinutes.of("160"));
        assertThat(a.breached()).isTrue();
    }

    @Test
    void subZeroReadingsAccumulateNothingAgainstAnUpperLimit() {
        ExposureAssessment a = monitor().assess(List.of(at(0, "-18"), at(45, "-17.5")), after(45));
        assertThat(a.accumulated()).isEqualTo(DegreeMinutes.ZERO);
    }

    // ---- the rolling window ---------------------------------------------

    @Test
    void exposureOlderThanTheWindowIsNotCounted() {
        List<TemperatureReading> old = List.of(at(0, "12"), at(40, "12"));
        assertThat(monitor().assess(old, after(40)).breached()).isTrue();

        // same readings, assessed three hours later — outside the 1-hour window
        assertThat(monitor().assess(old, after(220)).accumulated()).isEqualTo(DegreeMinutes.ZERO);
    }

    @Test
    void readingsInTheFutureOfTheAssessmentAreIgnored() {
        ExposureAssessment a = monitor().assess(List.of(at(0, "12"), at(40, "12")), after(0));
        assertThat(a.accumulated()).isEqualTo(DegreeMinutes.ZERO);
    }

    // ---- robustness -----------------------------------------------------

    @Test
    void fewerThanTwoReadingsYieldNoExposure() {
        assertThat(monitor().assess(List.of(), after(10)).accumulated()).isEqualTo(DegreeMinutes.ZERO);
        assertThat(monitor().assess(List.of(at(5, "20")), after(10)).accumulated()).isEqualTo(DegreeMinutes.ZERO);
    }

    @Test
    void readingsAreIntegratedInTimeOrderRegardlessOfInputOrder() {
        ExposureAssessment ordered = monitor().assess(List.of(at(0, "8"), at(2, "12"), at(4, "8")), after(4));
        ExposureAssessment shuffled = monitor().assess(List.of(at(4, "8"), at(0, "8"), at(2, "12")), after(4));
        assertThat(shuffled.accumulated()).isEqualTo(ordered.accumulated());
    }

    // ---- the assessment -------------------------------------------------

    @Test
    void exactlyAtBudgetIsStillWithinBudget() {
        ExposureAssessment a = monitor().assess(List.of(at(0, "10"), at(30, "10")), after(30));
        assertThat(a.accumulated()).isEqualTo(a.budget());
        assertThat(a.withinBudget()).isTrue();
        assertThat(a.headroom()).isEqualTo(DegreeMinutes.ZERO);
    }

    @Test
    void headroomIsWhatIsLeftOfTheBudget() {
        ExposureAssessment a = monitor().assess(List.of(at(0, "8"), at(2, "12"), at(4, "8")), after(4));
        assertThat(a.headroom()).isEqualTo(DegreeMinutes.of("52"));
    }

    @Test
    void headroomIsNeverNegativeOnceBreached() {
        ExposureAssessment a = monitor().assess(List.of(at(0, "12"), at(40, "12")), after(40));
        assertThat(a.headroom()).isEqualTo(DegreeMinutes.ZERO);
    }

    @Test
    void theAssessmentCarriesWhenItWasMade() {
        assertThat(monitor().assess(List.of(at(0, "4")), after(10)).assessedAt()).isEqualTo(after(10));
    }

    // ---- policy validation ----------------------------------------------

    @Test
    void aPolicyNeedsAPositiveWindow() {
        assertThatThrownBy(() -> new ColdChainPolicy(LIMIT, DegreeMinutes.of("60"), Duration.ZERO))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void degreeMinutesAreNonNegative() {
        assertThatThrownBy(() -> DegreeMinutes.of("-1")).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void celsiusAllowsSubZeroAndComparesAgainstALimit() {
        assertThat(Celsius.of("-18").isAbove(LIMIT)).isFalse();
        assertThat(Celsius.of("8").isAbove(LIMIT)).isFalse();      // at the limit is not above it
        assertThat(Celsius.of("8.01").isAbove(LIMIT)).isTrue();
    }
}
