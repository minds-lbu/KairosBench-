package com.erp.order.application;

/** Raised when a requested order does not exist (maps to 404 at the web edge). */
public class OrderNotFound extends RuntimeException {
    public OrderNotFound(String message) { super(message); }
}
