package com.erp.order.domain.port;

/**
 * Outbound port to the inventory bounded context. Reservation lifecycle:
 * {@link #reserve} holds stock (returns the reservation id), {@link #commit}
 * finalises it on shipment, {@link #release} frees it on compensation/cancel.
 */
public interface StockPort {
    long reserve(String sku, int quantity, long orderId);
    void commit(long reservationId);
    void release(long reservationId);
}
