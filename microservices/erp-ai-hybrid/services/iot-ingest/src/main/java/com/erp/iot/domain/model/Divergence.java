package com.erp.iot.domain.model;

/**
 * The gap between what the ERP believes is on hand and what the shelf weighs.
 *
 * Negative delta = stock is missing relative to the books. Crucially, this value alone
 * cannot say *why*: shrinkage, a miscount, thermal drift, and a pick still awaiting its
 * gate scan all look identical here. Deciding between them is the job of the resolution
 * policy, and the reason a fixed threshold (C0) has a ceiling.
 */
public record Divergence(Sku sku, int believedUnits, double observedUnits) {

    public Divergence {
        if (sku == null) throw new IllegalArgumentException("sku required");
    }

    public double deltaUnits() { return observedUnits - believedUnits; }

    public double magnitudeUnits() { return Math.abs(deltaUnits()); }

    public boolean withinTolerance(double toleranceUnits) {
        return magnitudeUnits() <= toleranceUnits;
    }

    /** The on-hand figure the ERP would be corrected to. Never negative. */
    public int correctedUnits() { return Math.max(0, (int) Math.round(observedUnits)); }
}
