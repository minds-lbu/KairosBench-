package com.erp.gateway.infrastructure;

import com.erp.gateway.domain.AccessPolicy;
import com.erp.gateway.domain.TokenVerifier;
import org.junit.jupiter.api.Test;
import org.springframework.cloud.gateway.filter.GatewayFilterChain;
import org.springframework.http.HttpStatus;
import org.springframework.mock.http.server.reactive.MockServerHttpRequest;
import org.springframework.mock.web.server.MockServerWebExchange;
import org.springframework.web.server.ServerWebExchange;
import reactor.core.publisher.Mono;

import java.util.List;
import java.util.concurrent.atomic.AtomicReference;

import static org.assertj.core.api.Assertions.assertThat;

/** Behaviour of the reactive JWT gate driven with a MockServerWebExchange. */
class JwtAuthGlobalFilterTest {

    private final AccessPolicy policy = new AccessPolicy(true, List.of("/api/auth/", "/actuator/"));
    private final TokenVerifier verifier = token ->
            token.equals("good") ? new TokenVerifier.Identity(true, "ada", "ADMIN") : TokenVerifier.Identity.invalid();
    private final JwtAuthGlobalFilter filter = new JwtAuthGlobalFilter(policy, verifier);

    private final AtomicReference<ServerWebExchange> passedOn = new AtomicReference<>();
    private final GatewayFilterChain chain = ex -> { passedOn.set(ex); return Mono.empty(); };

    @Test
    void openPathPassesWithoutToken() {
        var exchange = MockServerWebExchange.from(MockServerHttpRequest.post("/api/auth/login"));
        filter.filter(exchange, chain).block();
        assertThat(passedOn.get()).isNotNull();
    }

    @Test
    void protectedPathWithoutTokenIs401() {
        var exchange = MockServerWebExchange.from(MockServerHttpRequest.get("/api/orders"));
        filter.filter(exchange, chain).block();
        assertThat(passedOn.get()).isNull();                                   // routing not reached
        assertThat(exchange.getResponse().getStatusCode()).isEqualTo(HttpStatus.UNAUTHORIZED);
    }

    @Test
    void protectedPathWithValidTokenPassesAndPropagatesIdentity() {
        var exchange = MockServerWebExchange.from(
                MockServerHttpRequest.get("/api/orders").header("Authorization", "Bearer good"));
        filter.filter(exchange, chain).block();
        assertThat(passedOn.get()).isNotNull();
        assertThat(passedOn.get().getRequest().getHeaders().getFirst("X-Auth-Subject")).isEqualTo("ada");
        assertThat(passedOn.get().getRequest().getHeaders().getFirst("X-Auth-Roles")).isEqualTo("ADMIN");
    }

    @Test
    void protectedPathWithInvalidTokenIs401() {
        var exchange = MockServerWebExchange.from(
                MockServerHttpRequest.get("/api/orders").header("Authorization", "Bearer bad"));
        filter.filter(exchange, chain).block();
        assertThat(passedOn.get()).isNull();
        assertThat(exchange.getResponse().getStatusCode()).isEqualTo(HttpStatus.UNAUTHORIZED);
    }
}
