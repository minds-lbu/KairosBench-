package com.erp.product.domain.model;

import java.math.BigDecimal;
import java.math.RoundingMode;

/**
 * A quantity in a unit of measure — immutable, non-negative, 3 dp (HALF_UP),
 * matching the quantity precision ERP suites use for stock.
 *
 * <p>Fractional amounts are deliberate: the load cell reports grams, and the
 * unit count derived from it is not an integer until it is rounded by a
 * business rule that lives elsewhere.
 */
public record Quantity(BigDecimal amount, UnitOfMeasure uom) implements Comparable<Quantity> {

    public static final int SCALE = 3;

    public Quantity {
        if (amount == null) throw new IllegalArgumentException("amount must not be null");
        if (uom == null) throw new IllegalArgumentException("unit of measure must not be null");
        amount = amount.setScale(SCALE, RoundingMode.HALF_UP);
        if (amount.signum() < 0) throw new IllegalArgumentException("quantity must be >= 0: " + amount);
    }

    public static Quantity of(String amount, UnitOfMeasure uom) {
        return new Quantity(new BigDecimal(amount), uom);
    }

    public static Quantity zero(UnitOfMeasure uom) { return new Quantity(BigDecimal.ZERO, uom); }

    public Quantity plus(Quantity other) {
        requireSameUnit(other);
        return new Quantity(amount.add(other.amount), uom);
    }

    /** Subtraction; throws if the result would be negative — quantities do not go below zero. */
    public Quantity minus(Quantity other) {
        requireSameUnit(other);
        return new Quantity(amount.subtract(other.amount), uom);
    }

    public boolean isZero() { return amount.signum() == 0; }

    public boolean isLessThan(Quantity other) { return compareTo(other) < 0; }

    @Override public int compareTo(Quantity other) {
        requireSameUnit(other);
        return amount.compareTo(other.amount);
    }

    private void requireSameUnit(Quantity other) {
        if (other == null) throw new IllegalArgumentException("quantity must not be null");
        if (!uom.equals(other.uom))
            throw new IllegalArgumentException("unit mismatch: " + uom + " vs " + other.uom);
    }

    @Override public String toString() { return amount.toPlainString() + " " + uom; }
}
