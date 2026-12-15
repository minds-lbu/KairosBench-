package com.erp.inventory.domain.model;

/** Which way a movement type moves stock. A reversal applies the inverse. */
public enum MovementDirection {

    RECEIPT,
    ISSUE,
    TRANSFER;

    public MovementDirection inverse() {
        return switch (this) {
            case RECEIPT -> ISSUE;
            case ISSUE -> RECEIPT;
            case TRANSFER -> TRANSFER;
        };
    }
}
