package com.erp.inventory.domain.model;

/** Batch / lot identity for batch-managed materials. */
public record BatchNumber(String value) {
    public BatchNumber {
        if (value == null || value.isBlank()) throw new IllegalArgumentException("batch number required");
        value = value.trim();
    }
    @Override public String toString() { return value; }
}
