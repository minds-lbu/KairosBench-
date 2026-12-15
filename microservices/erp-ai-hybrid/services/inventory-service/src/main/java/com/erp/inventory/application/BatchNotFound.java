package com.erp.inventory.application;

import com.erp.inventory.domain.model.BatchNumber;

/** Raised when a batch is referenced but does not exist (404). */
public class BatchNotFound extends RuntimeException {
    public BatchNotFound(BatchNumber number) {
        super("no batch " + number);
    }
}
