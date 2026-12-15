package com.erp.inventory.application;

import com.erp.inventory.domain.model.StockSegmentKey;

/** Raised when a posting would take stock out of a segment that does not exist (404). */
public class StockSegmentNotFound extends RuntimeException {
    public StockSegmentNotFound(StockSegmentKey key) {
        super("no stock segment " + key);
    }
}
