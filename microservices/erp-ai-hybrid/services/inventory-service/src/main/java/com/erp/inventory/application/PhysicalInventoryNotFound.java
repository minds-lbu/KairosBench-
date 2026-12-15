package com.erp.inventory.application;

import com.erp.inventory.domain.model.DocumentNumber;

/** Raised when a count document is referenced but does not exist (404). */
public class PhysicalInventoryNotFound extends RuntimeException {
    public PhysicalInventoryNotFound(DocumentNumber number) {
        super("no physical-inventory document " + number);
    }
}
