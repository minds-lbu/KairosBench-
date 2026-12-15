package com.erp.product.domain.model;

/**
 * Volume-discount policy (a domain policy, not data): 10% from 50 units, 5% from
 * 10 units, otherwise none. Kept explicit so the tiers match the RAG knowledge
 * corpus the AI answers draw on.
 */
public final class VolumeDiscount {
    private VolumeDiscount() {}

    public static Rate rateFor(int quantity) {
        if (quantity >= 50) return Rate.of("0.10");
        if (quantity >= 10) return Rate.of("0.05");
        return Rate.ZERO;
    }
}
