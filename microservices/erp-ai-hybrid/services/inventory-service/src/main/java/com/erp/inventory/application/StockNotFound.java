package com.erp.inventory.application;

/** Raised when a sku has no stock record (→404). */
public class StockNotFound extends RuntimeException {
    public StockNotFound(String sku) { super("sku not found: " + sku); }
}
