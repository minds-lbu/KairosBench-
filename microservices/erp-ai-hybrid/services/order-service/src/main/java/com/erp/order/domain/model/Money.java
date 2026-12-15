package com.erp.order.domain.model;

import java.math.BigDecimal;
import java.math.RoundingMode;

/**
 * Money value object — an immutable, self-validating amount held at 2-decimal
 * scale (HALF_UP). Replaces the scattered {@code new BigDecimal(String.valueOf(..))}
 * + {@code setScale} arithmetic that used to live in the order controller.
 * Equality is by value (record). Negative amounts are rejected at construction,
 * so an invalid Money cannot exist.
 */
public record Money(BigDecimal amount) {

    public Money {
        if (amount == null) throw new IllegalArgumentException("amount must not be null");
        amount = amount.setScale(2, RoundingMode.HALF_UP);
        if (amount.signum() < 0) throw new IllegalArgumentException("amount must be >= 0: " + amount);
    }

    public static final Money ZERO = new Money(BigDecimal.ZERO);

    public static Money of(String v) { return new Money(new BigDecimal(v)); }
    public static Money of(double v) { return new Money(BigDecimal.valueOf(v)); }

    public Money plus(Money other) { return new Money(amount.add(other.amount)); }

    public Money minus(Money other) { return new Money(amount.subtract(other.amount)); }

    /** Multiply by a plain factor (e.g. a combined rate), re-scaled to 2 dp. */
    public Money times(BigDecimal factor) { return new Money(amount.multiply(factor)); }

    /** Multiply by a {@link Rate} (0..1), re-scaled to 2 dp. */
    public Money times(Rate rate) { return times(rate.value()); }

    public boolean isGreaterThanOrEqual(Money other) { return amount.compareTo(other.amount) >= 0; }
}
