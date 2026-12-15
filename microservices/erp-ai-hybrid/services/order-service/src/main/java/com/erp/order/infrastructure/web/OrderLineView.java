package com.erp.order.infrastructure.web;

import com.erp.order.domain.model.OrderLine;

import java.math.BigDecimal;

public record OrderLineView(String sku, int quantity, BigDecimal unitPrice,
                            BigDecimal discountRate, BigDecimal lineSubtotal, Long reservationId) {

    public static OrderLineView of(OrderLine l) {
        return new OrderLineView(l.sku(), l.quantity(), l.unitPrice().amount(),
                l.volumeDiscountRate().value(), l.lineSubtotal().amount(), l.reservationId());
    }
}
