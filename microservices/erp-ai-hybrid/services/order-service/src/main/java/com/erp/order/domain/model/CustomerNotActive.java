package com.erp.order.domain.model;

/** Raised when an order is placed for a non-ACTIVE customer (maps to 409). */
public final class CustomerNotActive extends DomainException {
    public CustomerNotActive(String message) { super(message); }
}
