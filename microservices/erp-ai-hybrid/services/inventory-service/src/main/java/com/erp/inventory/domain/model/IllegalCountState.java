package com.erp.inventory.domain.model;

/** Raised when a count-document transition is not legal from the current state (409). */
public class IllegalCountState extends RuntimeException {
    public IllegalCountState(DocumentNumber number, PhysicalInventoryStatus from, String attempted) {
        super("count " + number + " cannot be " + attempted + " from " + from);
    }
}
