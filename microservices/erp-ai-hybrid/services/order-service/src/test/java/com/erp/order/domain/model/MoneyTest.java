package com.erp.order.domain.model;

import org.junit.jupiter.api.Test;

import java.math.BigDecimal;

import static org.assertj.core.api.Assertions.*;

class MoneyTest {

    @Test
    void normalisesToTwoDecimalPlacesHalfUp() {
        assertThat(Money.of("10.005").amount()).isEqualByComparingTo("10.01");
        assertThat(Money.of("10.004").amount()).isEqualByComparingTo("10.00");
    }

    @Test
    void equalityIsByValueRegardlessOfScale() {
        assertThat(Money.of("10")).isEqualTo(Money.of("10.00"));
    }

    @Test
    void rejectsNegativeAmounts() {
        assertThatThrownBy(() -> Money.of("-0.01")).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void arithmeticStaysScaledAndImmutable() {
        Money a = Money.of("19.99");
        Money b = a.plus(Money.of("0.01"));
        assertThat(b).isEqualTo(Money.of("20.00"));
        assertThat(a).isEqualTo(Money.of("19.99"));          // unchanged
        assertThat(Money.of("100").times(new BigDecimal("0.1"))).isEqualTo(Money.of("10.00"));
    }

    @Test
    void comparisonSupportsFreeShippingThreshold() {
        assertThat(Money.of("50.00").isGreaterThanOrEqual(Money.of("50.00"))).isTrue();
        assertThat(Money.of("49.99").isGreaterThanOrEqual(Money.of("50.00"))).isFalse();
    }
}
