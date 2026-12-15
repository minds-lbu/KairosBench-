package com.erp.inventory;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.scheduling.annotation.EnableScheduling;

/**
 * Inventory service — on-hand stock, the reservation lifecycle (hold → commit /
 * release / expire), and an append-only movement ledger.
 *
 * Hexagonal DDD structure:
 *   domain/        — StockItem + Reservation aggregates, Sku value object,
 *                    the no-oversell invariant, and outbound ports
 *   application/   — reserve / release / commit / sweep use cases (framework-light)
 *   infrastructure — web (REST) + persistence (JPA, pessimistic-locked) adapters
 *                    and the scheduled TTL sweeper
 *
 * The pessimistic lock on the StockItem aggregate is the no-oversell mechanism;
 * see the `ddd` / `tdd` skills for the conventions this service follows.
 */
@SpringBootApplication
@EnableScheduling
public class InventoryServiceApplication {
    public static void main(String[] args) {
        SpringApplication.run(InventoryServiceApplication.class, args);
    }
}
