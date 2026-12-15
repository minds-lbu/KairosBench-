package com.erp.customer.domain.model;

/** Raised when a charge exceeds available credit (→402 Payment Required). */
public class InsufficientCredit extends RuntimeException {
    public InsufficientCredit() { super("insufficient_credit"); }
}
