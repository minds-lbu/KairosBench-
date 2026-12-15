package com.erp.inventory.domain.model;

/** Raised when a reservation transition is attempted from a non-HELD state (409). */
public class IllegalReservationState extends RuntimeException {
    public IllegalReservationState(String message) { super(message); }
}
