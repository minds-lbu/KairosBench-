package com.erp.product;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * Product catalog — pricing, tax class, category, and an active flag.
 *
 * Hexagonal DDD structure:
 *   domain/        — Product aggregate with the pricing behaviour (quote), the
 *                    VolumeDiscount policy, Money/Rate/LineQuote value objects,
 *                    and the outbound port
 *   application/   — catalog upsert / quote use cases (framework-light)
 *   infrastructure — web (REST) + persistence (JPA) adapters
 *
 * See the `ddd` / `tdd` skills for the conventions this service follows.
 */
@SpringBootApplication
public class ProductServiceApplication {
    public static void main(String[] args) {
        SpringApplication.run(ProductServiceApplication.class, args);
    }
}
