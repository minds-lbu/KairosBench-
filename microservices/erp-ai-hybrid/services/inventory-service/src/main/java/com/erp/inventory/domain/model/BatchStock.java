package com.erp.inventory.domain.model;

/** How much of one batch is available to pick — the input to FEFO allocation. */
public record BatchStock(Batch batch, Quantity available) {
    public BatchStock {
        if (batch == null) throw new IllegalArgumentException("batch required");
        if (available == null) throw new IllegalArgumentException("available quantity required");
    }
}
