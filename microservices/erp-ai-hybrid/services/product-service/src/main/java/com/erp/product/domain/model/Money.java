package com.erp.product.domain.model;

import java.math.BigDecimal;
import java.math.RoundingMode;

/** Money value object — immutable, 2-dp (HALF_UP), non-negative. */
public record Money(BigDecimal amount) {
    public Money {
        if (amount == null) throw new IllegalArgumentException("amount must not be null");
        amount = amount.setScale(2, RoundingMode.HALF_UP);
        if (amount.signum() < 0) throw new IllegalArgumentException("amount must be >= 0: " + amount);
    }
    public static final Money ZERO = new Money(BigDecimal.ZERO);
    public static Money of(String v) { return new Money(new BigDecimal(v)); }
    public Money times(BigDecimal factor) { return new Money(amount.multiply(factor)); }
    public Money times(int n) { return new Money(amount.multiply(BigDecimal.valueOf(n))); }
    public Money times(Rate r) { return times(r.value()); }
    public Money plus(Money o) { return new Money(amount.add(o.amount)); }
}
