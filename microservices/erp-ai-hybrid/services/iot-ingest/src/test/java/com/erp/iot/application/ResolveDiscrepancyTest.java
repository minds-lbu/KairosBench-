package com.erp.iot.application;

import com.erp.iot.domain.model.Action;
import com.erp.iot.domain.model.DeviceId;
import com.erp.iot.domain.model.Discrepancy;
import com.erp.iot.domain.model.Divergence;
import com.erp.iot.domain.model.OutagePolicy;
import com.erp.iot.domain.model.RequestClass;
import com.erp.iot.domain.model.Resolution;
import com.erp.iot.domain.model.Sku;
import com.erp.iot.domain.model.ToleranceRule;
import com.erp.iot.support.Fakes;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.time.Instant;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * The experiment's core: same discrepancy, two decision procedures, three outage
 * policies. Every assertion here corresponds to a row the oracle scores.
 */
class ResolveDiscrepancyTest {

    private static final Sku SKU = Sku.of("SKU-900");

    private Fakes.RecordingActuator actuator;
    private Fakes.RecordingResults results;
    private Fakes.StubAdvisor advisor;
    private final ToleranceRule rule = new ToleranceRule(0.75, 3.0);

    @BeforeEach
    void setUp() {
        actuator = new Fakes.RecordingActuator();
        results = new Fakes.RecordingResults();
        advisor = new Fakes.StubAdvisor();
    }

    private Discrepancy discrepancy(double observedUnits, long persistedMillis) {
        return Discrepancy.of(SKU, DeviceId.of("shelf-a1"), new Divergence(SKU, 12, observedUnits),
                42L, Instant.parse("2026-08-01T09:00:00Z"), List.of(12.0, 11.9, observedUnits),
                persistedMillis);
    }

    private ResolveDiscrepancy resolver(RequestClass requestClass, OutagePolicy policy) {
        return new ResolveDiscrepancy(rule, advisor, actuator, results, requestClass, policy);
    }

    // ---------------------------------------------------------------- Class C0

    @Test
    void c0_resolves_from_the_rule_and_never_consults_the_ai_layer() {
        Resolution resolution = resolver(RequestClass.C0, OutagePolicy.FAIL_OPEN)
                .resolve(discrepancy(11.0, 5_000));
        assertThat(resolution.source()).isEqualTo(Resolution.Source.RULE);
        assertThat(advisor.calls).isZero();
    }

    @Test
    void c0_writes_the_correction_when_the_rule_says_adjust() {
        resolver(RequestClass.C0, OutagePolicy.FAIL_OPEN).resolve(discrepancy(11.0, 5_000));
        assertThat(actuator.writes).singleElement()
                .satisfies(w -> assertThat(w.units()).isEqualTo(11));
    }

    @Test
    void c0_writes_nothing_when_the_divergence_is_inside_tolerance() {
        resolver(RequestClass.C0, OutagePolicy.FAIL_OPEN).resolve(discrepancy(11.5, 5_000));
        assertThat(actuator.writes).isEmpty();
    }

    @Test
    void c0_misreads_a_pick_in_flight_as_stock_to_correct() {
        // The structural ceiling on the rule: a one-unit gap two seconds old is almost
        // certainly a pick awaiting its gate scan, but C0 sees only the magnitude.
        Resolution resolution = resolver(RequestClass.C0, OutagePolicy.FAIL_OPEN)
                .resolve(discrepancy(11.0, 2_000));
        assertThat(resolution.action()).isEqualTo(Action.ADJUST);
        assertThat(actuator.writes).hasSize(1);
    }

    // ---------------------------------------------------------------- Class C1

    @Test
    void c1_uses_the_ai_decision_when_one_is_available() {
        advisor.answering(Resolution.ai(Action.IGNORE, "pick in flight, within scan window"));
        Resolution resolution = resolver(RequestClass.C1, OutagePolicy.FAIL_OPEN)
                .resolve(discrepancy(11.0, 2_000));
        assertThat(resolution.source()).isEqualTo(Resolution.Source.AI);
        assertThat(resolution.action()).isEqualTo(Action.IGNORE);
        assertThat(actuator.writes).isEmpty();   // the case C0 got wrong above
    }

    @Test
    void c1_writes_the_correction_when_the_ai_says_adjust() {
        advisor.answering(Resolution.ai(Action.ADJUST, "persistent divergence, likely shrinkage"));
        resolver(RequestClass.C1, OutagePolicy.FAIL_OPEN).resolve(discrepancy(11.0, 90_000));
        assertThat(actuator.writes).singleElement()
                .satisfies(w -> assertThat(w.units()).isEqualTo(11));
    }

    // ---------------------------------------------------- AI outage semantics

    @Test
    void fail_open_falls_back_to_the_rule_and_still_mutates_erp_state() {
        // The write-path cost of fail_open: the system stays live, but this correction
        // was made with no AI guidance and the oracle will charge for it if it is wrong.
        advisor.silent();
        Resolution resolution = resolver(RequestClass.C1, OutagePolicy.FAIL_OPEN)
                .resolve(discrepancy(11.0, 2_000));
        assertThat(resolution.source()).isEqualTo(Resolution.Source.RULE);
        assertThat(resolution.degraded()).isTrue();
        assertThat(actuator.writes).hasSize(1);
    }

    @Test
    void fail_closed_writes_nothing_and_leaves_the_discrepancy_open() {
        // No wrong mutations — but belief–truth divergence now accrues for the whole
        // outage, which is the number that makes the contrast a real trade-off.
        advisor.silent();
        Resolution resolution = resolver(RequestClass.C1, OutagePolicy.FAIL_CLOSED)
                .resolve(discrepancy(11.0, 2_000));
        assertThat(resolution.source()).isEqualTo(Resolution.Source.NONE);
        assertThat(resolution.degraded()).isTrue();
        assertThat(actuator.writes).isEmpty();
    }

    @Test
    void shed_drops_the_decision_and_records_why() {
        advisor.silent();
        Resolution resolution = resolver(RequestClass.C1, OutagePolicy.SHED)
                .resolve(discrepancy(11.0, 2_000));
        assertThat(resolution.source()).isEqualTo(Resolution.Source.NONE);
        assertThat(resolution.rationale()).isEqualTo("shed_under_pressure");
        assertThat(actuator.writes).isEmpty();
    }

    // ---------------------------------------------------------------- auditing

    @Test
    void every_outcome_is_published_with_its_provenance_so_the_oracle_can_score_it() {
        advisor.silent();
        resolver(RequestClass.C1, OutagePolicy.FAIL_CLOSED).resolve(discrepancy(11.0, 2_000));
        assertThat(results.rows).hasSize(1);
        assertThat(results.rows.get(0).requestClass()).isEqualTo(RequestClass.C1);
        assertThat(results.last().source()).isEqualTo(Resolution.Source.NONE);
    }

    @Test
    void a_decision_is_published_even_when_nothing_is_written() {
        // Silence upstream would look identical to "no discrepancy ever happened" and
        // the accuracy denominator would be wrong.
        resolver(RequestClass.C0, OutagePolicy.FAIL_OPEN).resolve(discrepancy(11.5, 5_000));
        assertThat(actuator.writes).isEmpty();
        assertThat(results.rows).hasSize(1);
    }

    // ------------------------------------------------- actuation dispatch

    @Test
    void adjust_corrects_the_book_figure() {
        resolver(RequestClass.C0, OutagePolicy.FAIL_OPEN).resolve(discrepancy(11.0, 5_000));
        assertThat(actuator.corrections()).singleElement()
                .satisfies(w -> assertThat(w.units()).isEqualTo(11));
        assertThat(actuator.counts()).isEmpty();
    }

    /**
     * The outcome finally means what it says: raise a recount, leave the book alone.
     * Under the legacy upsert adapter both branches overwrote the quantity, which is why
     * switching {@code IOT_ACTUATION_MODE} needs a B7 re-baseline.
     */
    @Test
    void flag_for_count_raises_a_recount_instead_of_correcting() {
        // 5 units out — at or beyond the recount threshold, so the rule refuses to adjust
        resolver(RequestClass.C0, OutagePolicy.FAIL_OPEN).resolve(discrepancy(7.0, 5_000));
        assertThat(actuator.counts()).singleElement()
                .satisfies(w -> assertThat(w.units()).isEqualTo(7));
        assertThat(actuator.corrections()).isEmpty();
    }

    /** Both acting outcomes stay reachable from either class — the pairing depends on it. */
    @Test
    void c1_can_reach_both_acting_outcomes_just_as_c0_can() {
        advisor.answering(Resolution.ai(Action.FLAG_FOR_COUNT, "divergence too large to adjust blind"));
        resolver(RequestClass.C1, OutagePolicy.FAIL_OPEN).resolve(discrepancy(11.0, 90_000));
        assertThat(actuator.counts()).hasSize(1);

        actuator.writes.clear();
        advisor.answering(Resolution.ai(Action.ADJUST, "persistent divergence"));
        resolver(RequestClass.C1, OutagePolicy.FAIL_OPEN).resolve(discrepancy(11.0, 90_000));
        assertThat(actuator.corrections()).hasSize(1);
    }

    /** Every write carries the discrepancy id, so a posting joins back to its decision. */
    @Test
    void an_actuation_carries_the_decision_id() {
        Discrepancy d = discrepancy(11.0, 5_000);
        resolver(RequestClass.C0, OutagePolicy.FAIL_OPEN).resolve(d);
        assertThat(actuator.writes).singleElement()
                .satisfies(w -> assertThat(w.decisionId()).isEqualTo(d.id()));
    }
}
