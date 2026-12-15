package com.erp.inventory.domain.model;

/** A plant / site — the top of the organisational structure stock is held against. */
public record Plant(String code) {
    public Plant {
        if (code == null || code.isBlank()) throw new IllegalArgumentException("plant code required");
        code = code.trim();
    }
    @Override public String toString() { return code; }
}
