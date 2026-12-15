package com.erp.inventory.domain.model;

import java.math.BigDecimal;

/**
 * The net effect of a document on one stock segment — signed, because a document
 * can both take from and give to the same segment. This is the only signed
 * quantity in the model; {@link Quantity} itself stays non-negative.
 */
public record SegmentDelta(StockSegmentKey segment, BigDecimal amount, UnitOfMeasure uom) {

    public SegmentDelta {
        if (segment == null) throw new IllegalArgumentException("segment required");
        if (amount == null) throw new IllegalArgumentException("amount required");
        if (uom == null) throw new IllegalArgumentException("unit of measure required");
        amount = amount.setScale(Quantity.SCALE, java.math.RoundingMode.HALF_UP);
    }

    public boolean isIncrease() { return amount.signum() > 0; }

    public boolean isDecrease() { return amount.signum() < 0; }

    /** The unsigned size of the change. */
    public Quantity magnitude() { return new Quantity(amount.abs(), uom); }

    @Override public String toString() { return segment + " " + amount.toPlainString() + " " + uom; }
}
