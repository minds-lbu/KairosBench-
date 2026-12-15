package com.erp.order.domain.model;

/**
 * Base type for domain-rule violations. The domain layer stays free of HTTP /
 * framework types; the web adapter maps these to status codes.
 */
public sealed class DomainException extends RuntimeException
        permits IllegalOrderTransition, CustomerNotActive {
    public DomainException(String message) { super(message); }
}
