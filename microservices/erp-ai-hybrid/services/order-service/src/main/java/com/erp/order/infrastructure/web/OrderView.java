package com.erp.order.infrastructure.web;

import com.erp.order.domain.model.Order;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;

/**
 * Response DTO — the wire shape of an order. Field names/types are identical to
 * the original service so the HTTP contract (and the benchmarks that depend on
 * it) is unchanged. Built from the {@link Order} aggregate at the web edge.
 */
public record OrderView(Long id, Long customerId, String status, BigDecimal subtotal, BigDecimal discount,
                        BigDecimal tax, BigDecimal shipping, BigDecimal total, Instant createdAt,
                        List<OrderLineView> lines) {

    public static OrderView of(Order o) {
        return new OrderView(o.id(), o.customerId().value(), o.status().name(),
                o.subtotal().amount(), o.discount().amount(), o.tax().amount(),
                o.shipping().amount(), o.total().amount(), o.createdAt(),
                o.lines().stream().map(OrderLineView::of).toList());
    }
}
