package com.erp.order.infrastructure.client;

import com.erp.order.domain.model.CustomerId;
import com.erp.order.domain.model.Money;
import com.erp.order.domain.model.Rate;
import com.erp.order.domain.port.CustomerPort;
import org.springframework.http.HttpStatus;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientResponseException;
import org.springframework.web.server.ResponseStatusException;

import java.math.BigDecimal;
import java.util.Map;

/**
 * ACL adapter to customer-service. Translates the foreign JSON into domain
 * value objects and downstream HTTP errors into {@link ResponseStatusException}
 * (preserving the original status semantics: 402 insufficient credit, 409
 * suspended). Raw maps never leave this class.
 */
public class CustomerRestAdapter implements CustomerPort {

    private final RestClient client;

    public CustomerRestAdapter(RestClient client) { this.client = client; }

    @Override
    public CustomerAccount fetch(CustomerId customerId) {
        try {
            Map<?, ?> c = client.get().uri("/customers/{id}", customerId.value())
                    .retrieve().body(Map.class);
            boolean active = c != null && "ACTIVE".equals(c.get("status"));
            Rate tier = c == null ? Rate.ZERO : new Rate(new BigDecimal(String.valueOf(c.get("discountRate"))));
            return new CustomerAccount(active, tier);
        } catch (RestClientResponseException e) {
            throw new ResponseStatusException(HttpStatus.valueOf(e.getStatusCode().value()), "customer lookup failed");
        }
    }

    @Override
    public void chargeCredit(CustomerId customerId, Money amount) {
        try {
            client.post().uri("/customers/{id}/credit/charge", customerId.value())
                    .body(Map.of("amount", amount.amount())).retrieve().toBodilessEntity();
        } catch (RestClientResponseException e) {
            throw new ResponseStatusException(HttpStatus.valueOf(e.getStatusCode().value()), "credit charge declined");
        }
    }

    @Override
    public void releaseCredit(CustomerId customerId, Money amount) {
        try {
            client.post().uri("/customers/{id}/credit/release", customerId.value())
                    .body(Map.of("amount", amount.amount())).retrieve().toBodilessEntity();
        } catch (RuntimeException ignored) { /* best effort */ }
    }
}
