package com.erp.product.infrastructure.web;

import com.erp.product.domain.model.LineQuote;
import com.erp.product.domain.model.Product;

import java.math.BigDecimal;

/** Response DTOs — wire shapes identical to the original service. */
public final class Views {
    private Views() {}

    public record ProductView(String sku, String name, String description, String category,
                              BigDecimal price, BigDecimal taxRate, boolean active) {
        public static ProductView of(Product p) {
            return new ProductView(p.sku(), p.name(), p.description(), p.category(),
                    p.price().amount(), p.taxRate().value(), p.active());
        }
    }

    public record LineQuoteView(String sku, int quantity, BigDecimal unitPrice, BigDecimal discountRate,
                                BigDecimal lineSubtotal, BigDecimal taxRate, BigDecimal taxAmount, BigDecimal lineTotal) {
        public static LineQuoteView of(LineQuote q) {
            return new LineQuoteView(q.sku(), q.quantity(), q.unitPrice().amount(), q.discountRate().value(),
                    q.lineSubtotal().amount(), q.taxRate().value(), q.taxAmount().amount(), q.lineTotal().amount());
        }
    }
}
