package com.erp.inventory.infrastructure.web;

import com.erp.inventory.domain.model.Reservation;
import com.erp.inventory.domain.model.StockItem;
import com.erp.inventory.domain.model.StockMovement;

import java.time.Instant;

/** Response DTOs — wire shapes identical to the original service. */
public final class Views {
    private Views() {}

    public record StockView(String sku, int quantity, int reserved, int available,
                            String warehouse, int reorderThreshold, boolean lowStock) {
        public static StockView of(StockItem s) {
            return new StockView(s.sku().value(), s.quantity(), s.reserved(), s.available(),
                    s.warehouse(), s.reorderThreshold(), s.lowStock());
        }
    }

    public record ReservationView(Long id, String sku, int quantity, String orderId, String status,
                                  Instant createdAt, Instant expiresAt) {
        public static ReservationView of(Reservation r) {
            return new ReservationView(r.id(), r.sku().value(), r.quantity(), r.orderId(),
                    r.status().name(), r.createdAt(), r.expiresAt());
        }
    }

    public record MovementView(Long id, String sku, int quantity, String type, String refId, Instant at) {
        public static MovementView of(StockMovement m) {
            return new MovementView(m.id(), m.sku().value(), m.quantity(), m.type().name(), m.refId(), m.at());
        }
    }
}
