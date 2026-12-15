package com.erp.inventory.domain.model;

/** How much of a reservation was allocated to one stock segment. */
public record SegmentHold(StockSegmentKey segment, Quantity quantity) {
    public SegmentHold {
        if (segment == null) throw new IllegalArgumentException("segment required");
        if (quantity == null || !quantity.isPositive())
            throw new IllegalArgumentException("hold quantity must be > 0");
    }
}
