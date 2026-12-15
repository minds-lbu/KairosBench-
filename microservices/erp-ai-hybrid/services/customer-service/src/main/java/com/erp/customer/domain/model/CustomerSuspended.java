package com.erp.customer.domain.model;

/** Raised when a suspended customer is charged or placed an order (→409). */
public class CustomerSuspended extends RuntimeException {
    public CustomerSuspended() { super("customer_suspended"); }
}
