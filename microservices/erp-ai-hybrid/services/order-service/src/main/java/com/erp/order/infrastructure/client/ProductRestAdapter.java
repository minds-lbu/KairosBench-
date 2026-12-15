package com.erp.order.infrastructure.client;

import com.erp.order.domain.model.LineQuote;
import com.erp.order.domain.model.Money;
import com.erp.order.domain.model.Rate;
import com.erp.order.domain.port.ProductCatalogPort;
import org.springframework.http.HttpStatus;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientResponseException;
import org.springframework.web.server.ResponseStatusException;

import java.math.BigDecimal;
import java.util.Map;

/** ACL adapter to product-service: turns a catalog quote into a {@link LineQuote}. */
public class ProductRestAdapter implements ProductCatalogPort {

    private final RestClient client;

    public ProductRestAdapter(RestClient client) { this.client = client; }

    @Override
    public LineQuote quote(String sku, int quantity) {
        try {
            Map<?, ?> q = client.post().uri("/products/{sku}/quote", sku)
                    .body(Map.of("quantity", quantity)).retrieve().body(Map.class);
            return new LineQuote(sku, quantity,
                    new Money(dec(q.get("unitPrice"))),
                    new Rate(dec(q.get("discountRate"))),
                    new Money(dec(q.get("lineSubtotal"))),
                    new Rate(dec(q.get("taxRate"))));
        } catch (RestClientResponseException e) {
            throw new ResponseStatusException(HttpStatus.valueOf(e.getStatusCode().value()), "pricing failed for " + sku);
        }
    }

    private static BigDecimal dec(Object o) { return new BigDecimal(String.valueOf(o)); }
}
