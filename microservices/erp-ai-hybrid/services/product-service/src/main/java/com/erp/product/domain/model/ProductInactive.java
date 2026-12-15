package com.erp.product.domain.model;

/** Raised when an inactive product is quoted/ordered (→409). */
public class ProductInactive extends RuntimeException {
    public ProductInactive(String sku) { super("product_inactive: " + sku); }
}
