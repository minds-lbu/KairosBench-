package com.erp.llmgateway.domain.model;

import org.junit.jupiter.api.Test;

import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;

class FailureModeTest {

    private static final AssistResult HEALTHY = new AssistResult(false, Map.of("answer", "hi"));
    private static final AssistResult DEGRADED = AssistResult.degraded("CallNotPermittedException");

    @Test
    void failOpenNeverPropagates() {
        assertThat(FailureMode.FAIL_OPEN.propagates(HEALTHY)).isFalse();
        assertThat(FailureMode.FAIL_OPEN.propagates(DEGRADED)).isFalse();
    }

    @Test
    void failClosedPropagatesOnlyWhenDegraded() {
        assertThat(FailureMode.FAIL_CLOSED.propagates(HEALTHY)).isFalse();
        assertThat(FailureMode.FAIL_CLOSED.propagates(DEGRADED)).isTrue();
    }

    @Test
    void parsesFromConfigDefaultingToFailOpen() {
        assertThat(FailureMode.from("fail_closed")).isEqualTo(FailureMode.FAIL_CLOSED);
        assertThat(FailureMode.from("FAIL_CLOSED")).isEqualTo(FailureMode.FAIL_CLOSED);
        assertThat(FailureMode.from("anything-else")).isEqualTo(FailureMode.FAIL_OPEN);
        assertThat(FailureMode.from(null)).isEqualTo(FailureMode.FAIL_OPEN);
    }

    @Test
    void fromRagReadsDegradedFlag() {
        assertThat(AssistResult.fromRag(Map.of("degraded", true, "answer", "")).isDegraded()).isTrue();
        assertThat(AssistResult.fromRag(Map.of("answer", "ok")).isDegraded()).isFalse();
    }
}
