package com.erp.order.domain.model;

/**
 * A line within the {@link Order} aggregate. Carries its priced values and,
 * once stock is held, the owning reservation id. Mutable only through the
 * aggregate root (reservation assignment); no identity of its own that outside
 * code references.
 */
public class OrderLine {
    private final String sku;
    private final int quantity;
    private final Money unitPrice;
    private final Rate volumeDiscountRate;
    private final Money lineSubtotal;
    private Long reservationId;   // null until stock is held

    OrderLine(String sku, int quantity, Money unitPrice, Rate volumeDiscountRate, Money lineSubtotal) {
        this.sku = sku;
        this.quantity = quantity;
        this.unitPrice = unitPrice;
        this.volumeDiscountRate = volumeDiscountRate;
        this.lineSubtotal = lineSubtotal;
    }

    static OrderLine fromQuote(LineQuote q) {
        return new OrderLine(q.sku(), q.quantity(), q.unitPrice(), q.volumeDiscountRate(), q.lineSubtotal());
    }

    /** Rehydrate from persistence (used by the repository adapter). */
    public static OrderLine rehydrate(String sku, int quantity, Money unitPrice,
                                      Rate volumeDiscountRate, Money lineSubtotal, Long reservationId) {
        OrderLine l = new OrderLine(sku, quantity, unitPrice, volumeDiscountRate, lineSubtotal);
        l.reservationId = reservationId;
        return l;
    }

    void assignReservation(Long reservationId) { this.reservationId = reservationId; }

    public String sku() { return sku; }
    public int quantity() { return quantity; }
    public Money unitPrice() { return unitPrice; }
    public Rate volumeDiscountRate() { return volumeDiscountRate; }
    public Money lineSubtotal() { return lineSubtotal; }
    public Long reservationId() { return reservationId; }
}
