package com.erp.order.domain.model;

/**
 * Fulfilment lifecycle. Forward transitions run
 * CONFIRMED → PICKING → PACKED → SHIPPED → DELIVERED; CANCELLED is reached from
 * any pre-SHIPPED state. Transition legality is enforced here, in the domain
 * (see {@code order-lifecycle.bpmn} and {@code data/knowledge/order-states.md}).
 */
public enum OrderStatus {
    CREATED, CONFIRMED, PICKING, PACKED, SHIPPED, DELIVERED, CANCELLED;

    /** The next state of the forward pipeline, or a rejection if none applies. */
    public OrderStatus next() {
        return switch (this) {
            case CONFIRMED -> PICKING;
            case PICKING -> PACKED;
            case PACKED -> SHIPPED;
            case SHIPPED -> DELIVERED;
            default -> throw new IllegalOrderTransition("cannot advance from " + this);
        };
    }

    /** Cancellation is allowed only before the order has shipped. */
    public boolean isCancellable() {
        return this != SHIPPED && this != DELIVERED && this != CANCELLED;
    }
}
