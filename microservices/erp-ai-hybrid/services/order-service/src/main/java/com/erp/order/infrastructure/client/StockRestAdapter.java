package com.erp.order.infrastructure.client;

import com.erp.order.domain.port.StockPort;
import org.springframework.web.client.RestClient;

import java.util.Map;

/** ACL adapter to inventory-service: reservation hold / commit / release. */
public class StockRestAdapter implements StockPort {

    private final RestClient client;

    public StockRestAdapter(RestClient client) { this.client = client; }

    @Override
    public long reserve(String sku, int quantity, long orderId) {
        Map<?, ?> res = client.post().uri("/stock/{sku}/reserve", sku)
                .body(Map.of("quantity", quantity, "orderId", String.valueOf(orderId)))
                .retrieve().body(Map.class);
        return ((Number) res.get("reservationId")).longValue();
    }

    @Override
    public void commit(long reservationId) {
        client.post().uri("/stock/reservations/{id}/commit", reservationId).retrieve().toBodilessEntity();
    }

    @Override
    public void release(long reservationId) {
        client.post().uri("/stock/reservations/{id}/release", reservationId).retrieve().toBodilessEntity();
    }
}
