package com.erp.order;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * Order service — the composite ERP flow (Class A saga) and its lifecycle,
 * plus the Class A' natural-language lookup via the AI path.
 *
 * Structured as a hexagonal (ports & adapters) DDD service:
 *   domain/        — the Order aggregate, value objects, and outbound ports
 *   application/   — the place-order saga + lifecycle use cases (framework-light)
 *   infrastructure — web (REST), persistence (JPA), client (ACL) adapters
 *
 * See docs/bpmn/order-saga.bpmn and order-lifecycle.bpmn for the process models,
 * and the `ddd` / `tdd` skills for the conventions this service follows.
 */
@SpringBootApplication
public class OrderServiceApplication {
    public static void main(String[] args) {
        SpringApplication.run(OrderServiceApplication.class, args);
    }
}
