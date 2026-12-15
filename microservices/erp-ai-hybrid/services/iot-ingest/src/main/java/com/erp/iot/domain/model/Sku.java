package com.erp.iot.domain.model;

/** Stock-keeping unit — the join between the physical shelf and the ERP's belief. */
public record Sku(String value) {

    public Sku {
        if (value == null || value.isBlank()) {
            throw new IllegalArgumentException("sku must not be blank");
        }
        value = value.trim().toUpperCase();
    }

    public static Sku of(String value) { return new Sku(value); }

    @Override public String toString() { return value; }
}
