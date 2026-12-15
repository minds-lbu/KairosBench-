package com.erp.product.domain.model;

import java.math.BigDecimal;

/** Rate value object — a proportion in [0,1] for discount and tax rates. */
public record Rate(BigDecimal value) {
    public Rate {
        if (value == null) throw new IllegalArgumentException("rate must not be null");
        if (value.signum() < 0 || value.compareTo(BigDecimal.ONE) > 0)
            throw new IllegalArgumentException("rate must be within [0,1]: " + value);
    }
    public static final Rate ZERO = new Rate(BigDecimal.ZERO);
    public static Rate of(String v) { return new Rate(new BigDecimal(v)); }
    public BigDecimal complement() { return BigDecimal.ONE.subtract(value); }
}
