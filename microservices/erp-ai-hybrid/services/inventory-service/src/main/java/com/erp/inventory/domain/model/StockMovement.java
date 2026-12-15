package com.erp.inventory.domain.model;

import java.time.Instant;

/**
 * An append-only ledger entry recording a stock movement. Value-like: created
 * once, never mutated. The ledger is the audit trail behind every reserve /
 * release / commit / expire / restock.
 */
public class StockMovement {

    public enum Type { RESERVE, RELEASE, COMMIT, EXPIRE, RESTOCK }

    private Long id;
    private final Sku sku;
    private final int quantity;
    private final Type type;
    private final String refId;
    private final Instant at;

    private StockMovement(Long id, Sku sku, int quantity, Type type, String refId, Instant at) {
        this.id = id;
        this.sku = sku;
        this.quantity = quantity;
        this.type = type;
        this.refId = refId;
        this.at = at;
    }

    public static StockMovement of(Sku sku, int quantity, Type type, String refId) {
        return new StockMovement(null, sku, quantity, type, refId, Instant.now());
    }

    public static StockMovement rehydrate(Long id, Sku sku, int quantity, Type type, String refId, Instant at) {
        return new StockMovement(id, sku, quantity, type, refId, at);
    }

    public void assignId(Long id) { this.id = id; }

    public Long id() { return id; }
    public Sku sku() { return sku; }
    public int quantity() { return quantity; }
    public Type type() { return type; }
    public String refId() { return refId; }
    public Instant at() { return at; }
}
