package com.erp.product.domain.model;

import java.util.Locale;

/** Unit of measure — a validated, case-normalised code (EA, BOX, KG, G). */
public record UnitOfMeasure(String code) {
    public UnitOfMeasure {
        if (code == null || code.isBlank()) throw new IllegalArgumentException("unit of measure required");
        code = code.trim().toUpperCase(Locale.ROOT);
    }
    @Override public String toString() { return code; }
}
