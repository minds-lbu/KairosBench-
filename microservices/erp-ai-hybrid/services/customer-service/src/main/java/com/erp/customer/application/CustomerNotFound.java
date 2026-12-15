package com.erp.customer.application;

/** Raised when a customer id does not exist (→404). */
public class CustomerNotFound extends RuntimeException {
    public CustomerNotFound(long id) { super("customer not found: " + id); }
}
