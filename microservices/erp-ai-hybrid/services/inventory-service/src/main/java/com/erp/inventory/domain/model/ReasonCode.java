package com.erp.inventory.domain.model;

/** Why a difference or a block was posted — the audit hook on every non-routine movement. */
public record ReasonCode(String value) {
    public ReasonCode {
        if (value == null || value.isBlank()) throw new IllegalArgumentException("reason code required");
        value = value.trim();
    }
    @Override public String toString() { return value; }
}
