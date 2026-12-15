package com.erp.inventory.domain.model;

/** Material-document identity. */
public record DocumentNumber(String value) {
    public DocumentNumber {
        if (value == null || value.isBlank()) throw new IllegalArgumentException("document number required");
        value = value.trim();
    }
    @Override public String toString() { return value; }
}
