package com.erp.iot.domain.model;

import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * The actuation-path classes. C2 (small multimodal model) and C3 (C2 escalating to the
 * LLM) join C0/C1 as further decision procedures over the SAME discrepancy, so every
 * arm is scored by the same oracle and stays paired.
 */
class RequestClassTest {

    @ParameterizedTest
    @CsvSource({"C0,C0", "c1,C1", "C2,C2", " c3 ,C3"})
    void parses_every_class(String raw, RequestClass expected) {
        assertThat(RequestClass.from(raw)).isEqualTo(expected);
    }

    @Test
    void anything_unrecognised_stays_the_original_default_c1() {
        assertThat(RequestClass.from(null)).isEqualTo(RequestClass.C1);
        assertThat(RequestClass.from("C9")).isEqualTo(RequestClass.C1);
    }

    @Test
    void only_c0_decides_without_the_ai_layer() {
        assertThat(RequestClass.C0.usesAi()).isFalse();
        assertThat(RequestClass.C1.usesAi()).isTrue();
        assertThat(RequestClass.C2.usesAi()).isTrue();
        assertThat(RequestClass.C3.usesAi()).isTrue();
    }

    @Test
    void only_the_new_classes_send_structured_context_so_c1_requests_stay_byte_identical() {
        assertThat(RequestClass.C1.sendsContext()).isFalse();
        assertThat(RequestClass.C2.sendsContext()).isTrue();
        assertThat(RequestClass.C3.sendsContext()).isTrue();
    }
}
