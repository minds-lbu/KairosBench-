package com.erp.inventory.domain.model;

import java.math.BigDecimal;
import java.math.RoundingMode;

/**
 * A temperature in degrees Celsius — 2 dp, and deliberately signed: a freezer
 * chain runs at −18 °C, so a non-negative quantity type is the wrong shape here.
 */
public record Celsius(BigDecimal value) implements Comparable<Celsius> {

    public static final int SCALE = 2;

    public Celsius {
        if (value == null) throw new IllegalArgumentException("temperature required");
        value = value.setScale(SCALE, RoundingMode.HALF_UP);
    }

    public static Celsius of(String value) { return new Celsius(new BigDecimal(value)); }

    /** Strictly above: a reading exactly at the limit is in tolerance. */
    public boolean isAbove(Celsius limit) { return value.compareTo(limit.value) > 0; }

    /** How far above {@code limit} this reading is; zero when at or below it. */
    public BigDecimal excessAbove(Celsius limit) {
        BigDecimal excess = value.subtract(limit.value);
        return excess.signum() > 0 ? excess : BigDecimal.ZERO;
    }

    @Override public int compareTo(Celsius other) { return value.compareTo(other.value); }

    @Override public String toString() { return value.toPlainString() + "\u00b0C"; }
}
