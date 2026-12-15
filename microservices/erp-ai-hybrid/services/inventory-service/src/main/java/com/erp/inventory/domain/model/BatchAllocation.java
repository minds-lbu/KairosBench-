package com.erp.inventory.domain.model;

/** How much to draw from one batch to satisfy a requirement. */
public record BatchAllocation(BatchNumber batch, Quantity quantity) {
    public BatchAllocation {
        if (batch == null) throw new IllegalArgumentException("batch required");
        if (quantity == null || !quantity.isPositive())
            throw new IllegalArgumentException("allocation quantity must be > 0");
    }
}
