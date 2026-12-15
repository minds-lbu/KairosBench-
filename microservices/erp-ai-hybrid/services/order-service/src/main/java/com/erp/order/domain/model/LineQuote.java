package com.erp.order.domain.model;

/**
 * A priced order line as returned by the product catalog (already
 * volume-discounted). This is the value object the catalog ACL translates the
 * foreign product-service JSON into — raw {@code Map<?,?>} never reaches the
 * domain. {@code lineSubtotal} is the extended price after the volume discount,
 * before tier discount and tax.
 */
public record LineQuote(String sku, int quantity, Money unitPrice,
                        Rate volumeDiscountRate, Money lineSubtotal, Rate taxRate) {
    public LineQuote {
        if (sku == null || sku.isBlank()) throw new IllegalArgumentException("sku required");
        if (quantity <= 0) throw new IllegalArgumentException("quantity must be > 0");
    }
}
