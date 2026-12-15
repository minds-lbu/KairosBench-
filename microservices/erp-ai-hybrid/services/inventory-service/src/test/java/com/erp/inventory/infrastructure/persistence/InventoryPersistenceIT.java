package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.*;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.jdbc.AutoConfigureTestDatabase;
import org.springframework.boot.test.autoconfigure.orm.jpa.DataJpaTest;
import org.springframework.context.annotation.Import;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;

import java.time.Duration;
import java.time.Instant;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * Persistence integration test against real Postgres (Testcontainers). Verifies
 * stock/reservation/movement round-trips and that the sweeper query finds
 * expired HELD reservations.
 */
@Testcontainers
@DataJpaTest
@AutoConfigureTestDatabase(replace = AutoConfigureTestDatabase.Replace.NONE)
@Import({StockItemsAdapter.class, ReservationsAdapter.class, MovementsAdapter.class})
class InventoryPersistenceIT {

    @Container
    static PostgreSQLContainer<?> pg = new PostgreSQLContainer<>("postgres:16-alpine");

    @DynamicPropertySource
    static void datasource(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url", pg::getJdbcUrl);
        r.add("spring.datasource.username", pg::getUsername);
        r.add("spring.datasource.password", pg::getPassword);
        r.add("spring.jpa.hibernate.ddl-auto", () -> "create-drop");
    }

    @Autowired StockItemsAdapter stock;
    @Autowired ReservationsAdapter reservations;
    @Autowired MovementsAdapter movements;

    @Test
    void stockRoundTripsAndUpdatesInPlace() {
        StockItem saved = stock.save(StockItem.create(new Sku("SKU-1"), 10));
        assertThat(saved.id()).isNotNull();

        StockItem loaded = stock.findBySku(new Sku("SKU-1")).orElseThrow();
        loaded.hold(3);
        stock.save(loaded);

        StockItem reloaded = stock.findForUpdate(new Sku("SKU-1")).orElseThrow();
        assertThat(reloaded.reserved()).isEqualTo(3);
        assertThat(reloaded.available()).isEqualTo(7);
    }

    @Test
    void sweeperQueryFindsExpiredHeldReservations() {
        reservations.save(Reservation.hold(new Sku("SKU-1"), 2, "o", Duration.ofSeconds(-1)));  // already expired
        reservations.save(Reservation.hold(new Sku("SKU-1"), 2, "o", Duration.ofHours(1)));     // fresh

        assertThat(reservations.findHeldExpiredBefore(Instant.now())).hasSize(1);
    }

    @Test
    void movementLedgerIsNewestFirst() {
        movements.append(StockMovement.of(new Sku("SKU-1"), 1, StockMovement.Type.RESERVE, "1"));
        movements.append(StockMovement.of(new Sku("SKU-1"), 1, StockMovement.Type.RELEASE, "1"));
        assertThat(movements.findBySkuNewestFirst(new Sku("SKU-1")))
                .extracting(m -> m.type().name())
                .containsExactly("RELEASE", "RESERVE");
    }
}
