package com.erp.inventory.domain.model;

import java.time.Instant;

/**
 * Reservation aggregate root — the lifecycle of a single stock hold. It
 * references the {@link Sku} and the owning order by value, and guards its own
 * state transitions (a hold can only be released/committed/expired while HELD).
 * The effect on physical stock is applied to the {@link StockItem} aggregate by
 * the application service within the same locked transaction.
 */
public class Reservation {

    private Long id;
    private final Sku sku;
    private final int quantity;
    private final String orderId;         // nullable
    private ReservationStatus status;
    private final Instant createdAt;
    private final Instant expiresAt;

    private Reservation(Long id, Sku sku, int quantity, String orderId,
                        ReservationStatus status, Instant createdAt, Instant expiresAt) {
        this.id = id;
        this.sku = sku;
        this.quantity = quantity;
        this.orderId = orderId;
        this.status = status;
        this.createdAt = createdAt;
        this.expiresAt = expiresAt;
    }

    /** Open a new HELD reservation with a TTL. */
    public static Reservation hold(Sku sku, int quantity, String orderId, java.time.Duration ttl) {
        if (quantity <= 0) throw new IllegalArgumentException("quantity must be > 0");
        Instant now = Instant.now();
        return new Reservation(null, sku, quantity, orderId, ReservationStatus.HELD, now, now.plus(ttl));
    }

    public static Reservation rehydrate(Long id, Sku sku, int quantity, String orderId,
                                        ReservationStatus status, Instant createdAt, Instant expiresAt) {
        return new Reservation(id, sku, quantity, orderId, status, createdAt, expiresAt);
    }

    public void release() { transitionFromHeld(ReservationStatus.RELEASED); }
    public void commit()  { transitionFromHeld(ReservationStatus.COMMITTED); }
    public void expire()  { transitionFromHeld(ReservationStatus.EXPIRED); }

    public boolean isExpiredAt(Instant now) {
        return status == ReservationStatus.HELD && expiresAt.isBefore(now);
    }

    private void transitionFromHeld(ReservationStatus target) {
        if (status != ReservationStatus.HELD)
            throw new IllegalReservationState("reservation not held (is " + status + ")");
        status = target;
    }

    public void assignId(Long id) { this.id = id; }

    public Long id() { return id; }
    public Sku sku() { return sku; }
    public int quantity() { return quantity; }
    public String orderId() { return orderId; }
    public ReservationStatus status() { return status; }
    public Instant createdAt() { return createdAt; }
    public Instant expiresAt() { return expiresAt; }
}
