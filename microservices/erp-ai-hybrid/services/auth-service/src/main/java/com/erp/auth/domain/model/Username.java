package com.erp.auth.domain.model;

/** Username value object — validated, non-blank identity for a user account. */
public record Username(String value) {
    public Username {
        if (value == null || value.isBlank()) throw new IllegalArgumentException("username required");
        value = value.trim();
    }
    @Override public String toString() { return value; }
}
