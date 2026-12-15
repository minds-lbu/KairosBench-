package com.erp.gateway.infrastructure;

import com.erp.gateway.domain.AccessPolicy;
import com.erp.gateway.domain.TokenVerifier;
import org.springframework.cloud.gateway.filter.GatewayFilterChain;
import org.springframework.cloud.gateway.filter.GlobalFilter;
import org.springframework.core.Ordered;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.server.reactive.ServerHttpRequest;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ServerWebExchange;
import reactor.core.publisher.Mono;

import java.nio.charset.StandardCharsets;

/**
 * Inbound adapter: the stateless JWT gate at the single ingress. It delegates the
 * decisions to the domain ({@link AccessPolicy} + {@link TokenVerifier}) and only
 * handles the reactive plumbing — open paths pass through, protected paths need a
 * valid Bearer token whose identity is propagated downstream as trusted headers.
 */
@Component
public class JwtAuthGlobalFilter implements GlobalFilter, Ordered {

    private final AccessPolicy policy;
    private final TokenVerifier verifier;

    public JwtAuthGlobalFilter(AccessPolicy policy, TokenVerifier verifier) {
        this.policy = policy;
        this.verifier = verifier;
    }

    @Override
    public Mono<Void> filter(ServerWebExchange exchange, GatewayFilterChain chain) {
        String path = exchange.getRequest().getURI().getPath();
        if (!policy.isProtected(path)) return chain.filter(exchange);

        String header = exchange.getRequest().getHeaders().getFirst(HttpHeaders.AUTHORIZATION);
        if (header == null || !header.startsWith("Bearer ")) return unauthorized(exchange, "missing bearer token");

        TokenVerifier.Identity id = verifier.verify(header.substring(7).trim());
        if (!id.valid()) return unauthorized(exchange, "invalid token");

        ServerHttpRequest mutated = exchange.getRequest().mutate()
                .header("X-Auth-Subject", id.subject())
                .header("X-Auth-Roles", id.roles())
                .build();
        return chain.filter(exchange.mutate().request(mutated).build());
    }

    private Mono<Void> unauthorized(ServerWebExchange exchange, String reason) {
        var resp = exchange.getResponse();
        resp.setStatusCode(HttpStatus.UNAUTHORIZED);
        resp.getHeaders().add("WWW-Authenticate", "Bearer error=\"invalid_token\"");
        byte[] body = ("{\"error\":\"unauthorized\",\"reason\":\"" + reason + "\"}").getBytes(StandardCharsets.UTF_8);
        return resp.writeWith(Mono.just(resp.bufferFactory().wrap(body)));
    }

    @Override
    public int getOrder() { return -100; }   // run before routing
}
