package com.erp.inventory.domain.model;

/**
 * A storage bin — the finest organisational unit, and the one the physical rig
 * maps onto: one instrumented shelf is one bin.
 */
public record StorageBin(StorageLocation location, String code) {
    public StorageBin {
        if (location == null) throw new IllegalArgumentException("storage location required");
        if (code == null || code.isBlank()) throw new IllegalArgumentException("storage bin code required");
        code = code.trim();
    }
    public Plant plant() { return location.plant(); }
    public String path() { return location.path() + "/" + code; }
    @Override public String toString() { return path(); }
}
