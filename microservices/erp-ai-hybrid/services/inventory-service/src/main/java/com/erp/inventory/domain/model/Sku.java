package com.erp.inventory.domain.model;

/** Stock-keeping unit identity — a validated value object. */
public record Sku(String value) {
    public Sku {
        if (value == null || value.isBlank()) throw new IllegalArgumentException("sku required");
    }
    @Override public String toString() { return value; }
}
