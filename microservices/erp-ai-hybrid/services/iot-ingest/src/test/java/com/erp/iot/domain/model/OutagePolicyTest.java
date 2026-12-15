package com.erp.iot.domain.model;

import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;

class OutagePolicyTest {

    @Test
    void parses_the_shared_failure_mode_setting() {
        assertThat(OutagePolicy.from("fail_open")).isEqualTo(OutagePolicy.FAIL_OPEN);
        assertThat(OutagePolicy.from("FAIL_CLOSED")).isEqualTo(OutagePolicy.FAIL_CLOSED);
        assertThat(OutagePolicy.from("shed")).isEqualTo(OutagePolicy.SHED);
    }

    @Test
    void defaults_to_fail_open_for_an_unset_or_unknown_value() {
        assertThat(OutagePolicy.from(null)).isEqualTo(OutagePolicy.FAIL_OPEN);
        assertThat(OutagePolicy.from("nonsense")).isEqualTo(OutagePolicy.FAIL_OPEN);
    }

    @Test
    void only_fail_open_permits_a_write_while_the_ai_layer_is_down() {
        // This is the write-path reframing: fail_open keeps mutating ERP state with an
        // unguided fallback, fail_closed lets divergence accumulate instead.
        assertThat(OutagePolicy.FAIL_OPEN.writesOnOutage()).isTrue();
        assertThat(OutagePolicy.FAIL_CLOSED.writesOnOutage()).isFalse();
        assertThat(OutagePolicy.SHED.writesOnOutage()).isFalse();
    }

    @Test
    void shedding_is_recorded_distinctly_from_an_outage() {
        assertThat(OutagePolicy.SHED.outageReason()).isEqualTo("shed_under_pressure");
        assertThat(OutagePolicy.FAIL_CLOSED.outageReason()).isEqualTo("ai_unavailable");
    }
}
