package com.erp.product.domain.model;

/**
 * A fully decomposed line price produced by {@link Product#quote}. Value object;
 * the wire shape (field names) is unchanged so order-service's catalog ACL keeps
 * reading unitPrice / discountRate / lineSubtotal / taxRate.
 */
public record LineQuote(String sku, int quantity, Money unitPrice, Rate discountRate,
                        Money lineSubtotal, Rate taxRate, Money taxAmount, Money lineTotal) {}
