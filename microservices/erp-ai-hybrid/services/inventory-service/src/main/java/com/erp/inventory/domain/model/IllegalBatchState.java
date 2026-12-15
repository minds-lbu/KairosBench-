package com.erp.inventory.domain.model;

/** Raised when a batch status transition is not legal from the current state (409). */
public class IllegalBatchState extends RuntimeException {
    public IllegalBatchState(BatchNumber batch, BatchStatus from, String attempted) {
        super("batch " + batch + " cannot be " + attempted + " from " + from);
    }
}
