package com.erp.inventory.application;

/** Raised when a reservation id does not exist (→404). */
public class ReservationNotFound extends RuntimeException {
    public ReservationNotFound(long id) { super("reservation not found: " + id); }
}
