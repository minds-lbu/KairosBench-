package com.erp.gateway;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * API gateway — the single ingress and root of every trace. Routes live in
 * application.yml; the stateless JWT gate is a {@code GlobalFilter}.
 *
 * Hexagonal structure (thin, reactive):
 *   domain/        — AccessPolicy (open-path / enabled rules) + TokenVerifier port
 *   infrastructure — JwtTokenVerifier (JJWT adapter) + JwtAuthGlobalFilter (the
 *                    reactive inbound adapter delegating to the domain)
 *
 * See the `ddd` / `tdd` skills for the conventions this service follows.
 */
@SpringBootApplication
public class ApiGatewayApplication {
    public static void main(String[] args) {
        SpringApplication.run(ApiGatewayApplication.class, args);
    }
}
