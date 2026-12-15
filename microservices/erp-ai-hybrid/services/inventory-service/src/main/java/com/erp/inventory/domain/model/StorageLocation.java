package com.erp.inventory.domain.model;

/** A storage location within a plant. */
public record StorageLocation(Plant plant, String code) {
    public StorageLocation {
        if (plant == null) throw new IllegalArgumentException("plant required");
        if (code == null || code.isBlank()) throw new IllegalArgumentException("storage location code required");
        code = code.trim();
    }
    public String path() { return plant.code() + "/" + code; }
    @Override public String toString() { return path(); }
}
