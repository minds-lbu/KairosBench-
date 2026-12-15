package com.erp.customer.domain.model;

import java.math.BigDecimal;

/** Membership tier and its order-discount rate (STANDARD 0%, SILVER 5%, GOLD 10%). */
public enum Tier {
    STANDARD("0.00"), SILVER("0.05"), GOLD("0.10");

    private final BigDecimal discountRate;
    Tier(String r) { this.discountRate = new BigDecimal(r); }

    public BigDecimal discountRate() { return discountRate; }
}
