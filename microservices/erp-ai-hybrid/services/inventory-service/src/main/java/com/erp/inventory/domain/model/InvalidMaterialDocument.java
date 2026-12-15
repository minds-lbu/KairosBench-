package com.erp.inventory.domain.model;

/** A document that would violate a posting invariant — it is never constructed. */
public class InvalidMaterialDocument extends RuntimeException {
    public InvalidMaterialDocument(String message) { super(message); }
}
