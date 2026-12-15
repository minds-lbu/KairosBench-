package com.erp.inventory.domain.model;

import java.util.Locale;

/**
 * Unit of measure — a validated, case-normalised code.
 *
 * <p>Deliberately this context's own type rather than a shared one: product-service
 * owns the material master's UoM policy (conversion factors), inventory-service only
 * needs to record and compare the unit a document line was posted in. Same word,
 * two bounded contexts.
 */
public record UnitOfMeasure(String code) {
    public UnitOfMeasure {
        if (code == null || code.isBlank()) throw new IllegalArgumentException("unit of measure required");
        code = code.trim().toUpperCase(Locale.ROOT);
    }
    @Override public String toString() { return code; }
}
