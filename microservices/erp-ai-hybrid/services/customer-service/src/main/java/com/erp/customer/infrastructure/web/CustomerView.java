package com.erp.customer.infrastructure.web;

import com.erp.customer.domain.model.Customer;

import java.math.BigDecimal;

/** Response DTO — wire shape identical to the original service. */
public record CustomerView(Long id, String name, String email, String tier, String status,
                           BigDecimal creditLimit, BigDecimal outstanding,
                           BigDecimal availableCredit, BigDecimal discountRate) {
    public static CustomerView of(Customer c) {
        return new CustomerView(c.id(), c.name(), c.email(), c.tier().name(), c.status().name(),
                c.creditLine().limit().amount(), c.creditLine().outstanding().amount(),
                c.availableCredit().amount(), c.tier().discountRate());
    }
}
