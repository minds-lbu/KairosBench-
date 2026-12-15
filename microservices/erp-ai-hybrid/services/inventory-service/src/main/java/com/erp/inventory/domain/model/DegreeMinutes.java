package com.erp.inventory.domain.model;

import java.math.BigDecimal;
import java.math.RoundingMode;

/**
 * Cumulative thermal exposure: the integral of temperature above a limit over time.
 * The unit the cold-chain budget is denominated in — 2 °C over the limit for
 * 30 minutes is 60 degree-minutes, and so is 4 °C for 15 minutes.
 */
public record DegreeMinutes(BigDecimal value) implements Comparable<DegreeMinutes> {

    public static final int SCALE = 2;
    public static final DegreeMinutes ZERO = new DegreeMinutes(BigDecimal.ZERO);

    public DegreeMinutes {
        if (value == null) throw new IllegalArgumentException("degree-minutes required");
        value = value.setScale(SCALE, RoundingMode.HALF_UP);
        if (value.signum() < 0) throw new IllegalArgumentException("degree-minutes must be >= 0: " + value);
    }

    public static DegreeMinutes of(String value) { return new DegreeMinutes(new BigDecimal(value)); }

    public DegreeMinutes plus(DegreeMinutes other) { return new DegreeMinutes(value.add(other.value)); }

    /** Difference, floored at zero — a budget cannot be overdrawn into the negative. */
    public DegreeMinutes minusFlooring(DegreeMinutes other) {
        BigDecimal d = value.subtract(other.value);
        return d.signum() > 0 ? new DegreeMinutes(d) : ZERO;
    }

    public boolean exceeds(DegreeMinutes other) { return value.compareTo(other.value) > 0; }

    @Override public int compareTo(DegreeMinutes other) { return value.compareTo(other.value); }

    @Override public String toString() { return value.toPlainString() + " \u00b0C\u00b7min"; }
}
