package com.erp.inventory.domain.model;

/**
 * StockItem aggregate root — the consistency boundary for one sku's on-hand and
 * reserved counts. It enforces the no-oversell invariant (available = quantity −
 * reserved ≥ 0) and the reservation-effect rules; the application service takes
 * a pessimistic lock on this aggregate so concurrent orders cannot oversell.
 *
 *   hold    → reserve units (available drops)         [order placement]
 *   release → return a hold to available              [cancel / expiry]
 *   commit  → the reserved units physically leave      [shipment]
 */
public class StockItem {

    private Long id;                 // null until persisted
    private final Sku sku;
    private int quantity;            // physical on-hand
    private int reserved;            // held by open reservations
    private String warehouse;
    private int reorderThreshold;

    private StockItem(Long id, Sku sku, int quantity, int reserved, String warehouse, int reorderThreshold) {
        if (quantity < 0) throw new IllegalArgumentException("quantity must be >= 0");
        if (reserved < 0) throw new IllegalArgumentException("reserved must be >= 0");
        this.id = id;
        this.sku = sku;
        this.quantity = quantity;
        this.reserved = reserved;
        this.warehouse = warehouse == null ? "MAIN" : warehouse;
        this.reorderThreshold = reorderThreshold;
    }

    public static StockItem create(Sku sku, int quantity) {
        return new StockItem(null, sku, quantity, 0, "MAIN", 0);
    }

    public static StockItem rehydrate(Long id, Sku sku, int quantity, int reserved,
                                      String warehouse, int reorderThreshold) {
        return new StockItem(id, sku, quantity, reserved, warehouse, reorderThreshold);
    }

    public int available() { return quantity - reserved; }
    public boolean lowStock() { return available() <= reorderThreshold; }

    /** HOLD units against available stock; throws {@link InsufficientStock} if short. */
    public void hold(int qty) {
        requirePositive(qty);
        if (available() < qty) throw new InsufficientStock(available(), qty);
        reserved += qty;
    }

    /** Return a hold to available stock (cancellation / expiry). */
    public void release(int qty) {
        requirePositive(qty);
        reserved = Math.max(0, reserved - qty);
    }

    /** Finalise a hold: the reserved units physically leave (shipment). */
    public void commit(int qty) {
        requirePositive(qty);
        reserved = Math.max(0, reserved - qty);
        quantity = Math.max(0, quantity - qty);
    }

    /** Replace the physical on-hand count (admin upsert). */
    public void setOnHand(int qty) {
        if (qty < 0) throw new IllegalArgumentException("quantity must be >= 0");
        quantity = qty;
    }

    public void configure(String warehouse, Integer reorderThreshold) {
        if (warehouse != null) this.warehouse = warehouse;
        if (reorderThreshold != null) this.reorderThreshold = reorderThreshold;
    }

    public void assignId(Long id) { this.id = id; }

    private static void requirePositive(int qty) {
        if (qty <= 0) throw new IllegalArgumentException("quantity must be > 0");
    }

    public Long id() { return id; }
    public Sku sku() { return sku; }
    public int quantity() { return quantity; }
    public int reserved() { return reserved; }
    public String warehouse() { return warehouse; }
    public int reorderThreshold() { return reorderThreshold; }
}
