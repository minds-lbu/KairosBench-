package com.erp.product.application;

/** Raised when a sku does not exist in the catalog (→404). */
public class ProductNotFound extends RuntimeException {
    public ProductNotFound(String sku) { super("product not found: " + sku); }
}
