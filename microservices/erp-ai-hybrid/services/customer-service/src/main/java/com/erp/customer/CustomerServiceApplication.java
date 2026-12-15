package com.erp.customer;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * Customer service — accounts, membership tier, and a credit line.
 *
 * Hexagonal DDD structure:
 *   domain/        — Customer aggregate with an embedded CreditLine value object
 *                    (charge/release as immutable transitions), Tier, Money, and
 *                    the outbound port
 *   application/   — credit-check / charge / release use cases (framework-light)
 *   infrastructure — web (REST) + persistence (JPA, pessimistic-locked) adapters
 *
 * See the `ddd` / `tdd` skills for the conventions this service follows.
 */
@SpringBootApplication
public class CustomerServiceApplication {
    public static void main(String[] args) {
        SpringApplication.run(CustomerServiceApplication.class, args);
    }
}
