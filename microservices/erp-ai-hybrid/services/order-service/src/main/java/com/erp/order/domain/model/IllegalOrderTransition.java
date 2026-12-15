package com.erp.order.domain.model;

/** Raised when a fulfilment state transition is not permitted (maps to 409). */
public final class IllegalOrderTransition extends DomainException {
    public IllegalOrderTransition(String message) { super(message); }
}
