package com.erp.iot.domain.model;

import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

/** Class C0 — the deterministic control for the AI decision path. */
class ToleranceRuleTest {

    private static final Sku SKU = Sku.of("SKU-900");
    private final ToleranceRule rule = new ToleranceRule(0.75, 3.0);

    private Resolution resolve(double observed) {
        return rule.resolve(new Divergence(SKU, 12, observed));
    }

    @Test
    void a_divergence_inside_tolerance_is_ignored() {
        assertThat(resolve(11.5).action()).isEqualTo(Action.IGNORE);
    }

    @Test
    void a_divergence_beyond_tolerance_is_adjusted() {
        assertThat(resolve(11.0).action()).isEqualTo(Action.ADJUST);
    }

    @Test
    void a_divergence_at_the_recount_threshold_is_flagged_not_silently_adjusted() {
        assertThat(resolve(9.0).action()).isEqualTo(Action.FLAG_FOR_COUNT);
        assertThat(resolve(15.0).action()).isEqualTo(Action.FLAG_FOR_COUNT);
    }

    @Test
    void every_rule_decision_is_attributed_to_the_rule_and_is_not_degraded() {
        Resolution resolution = resolve(11.0);
        assertThat(resolution.source()).isEqualTo(Resolution.Source.RULE);
        assertThat(resolution.degraded()).isFalse();
        assertThat(resolution.rationale()).isNotBlank();
    }

    @Test
    void a_pick_in_flight_is_indistinguishable_from_shrinkage_to_the_rule() {
        // The structural limitation the C0/C1 comparison is designed to expose: both
        // situations present as the same magnitude, so the rule must answer them the
        // same way, and one of those answers is necessarily wrong.
        Resolution pickInFlight = resolve(11.0);
        Resolution realShrinkage = resolve(11.0);
        assertThat(pickInFlight.action()).isEqualTo(realShrinkage.action());
    }

    @Test
    void rejects_a_recount_threshold_that_does_not_exceed_the_tolerance() {
        assertThatThrownBy(() -> new ToleranceRule(1.0, 1.0))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
