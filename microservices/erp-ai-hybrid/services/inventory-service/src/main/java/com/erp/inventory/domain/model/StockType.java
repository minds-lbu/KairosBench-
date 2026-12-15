package com.erp.inventory.domain.model;

/**
 * The usability of a stock segment. Stock in quality inspection or blocked is
 * physically on hand but not available to promise — which is how a cold-chain
 * excursion takes units out of circulation without deleting them, and how they
 * come back on an explicit release.
 */
public enum StockType {

    UNRESTRICTED(true),
    QUALITY_INSPECTION(false),
    BLOCKED(false);

    private final boolean availableForUse;

    StockType(boolean availableForUse) { this.availableForUse = availableForUse; }

    /** True iff units in this stock type count towards available-to-promise. */
    public boolean availableForUse() { return availableForUse; }
}
