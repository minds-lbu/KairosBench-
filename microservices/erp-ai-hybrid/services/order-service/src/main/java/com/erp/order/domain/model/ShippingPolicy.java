package com.erp.order.domain.model;

/**
 * Shipping-cost policy: orders whose discounted subtotal reaches
 * {@code freeThreshold} ship free, otherwise a flat {@code fee} applies.
 */
public record ShippingPolicy(Money freeThreshold, Money fee) {
    public Money shippingFor(Money discountedSubtotal) {
        return discountedSubtotal.isGreaterThanOrEqual(freeThreshold) ? Money.ZERO : fee;
    }
}
