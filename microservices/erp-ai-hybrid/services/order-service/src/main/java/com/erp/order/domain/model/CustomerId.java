package com.erp.order.domain.model;

/** Identity of a customer in another bounded context — referenced by id only. */
public record CustomerId(long value) {
    public CustomerId {
        if (value <= 0) throw new IllegalArgumentException("customerId must be positive");
    }
}
