package com.erp.order.infrastructure.persistence;

import com.erp.order.domain.model.*;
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

import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * Persistence integration test against a real Postgres (Testcontainers, not H2).
 * Verifies the adapter maps the {@code Order} aggregate faithfully and — the key
 * saga risk — that the two saves (CREATED, then CONFIRMED + reservation ids) do
 * NOT duplicate line rows.
 */
@Testcontainers
@DataJpaTest
@AutoConfigureTestDatabase(replace = AutoConfigureTestDatabase.Replace.NONE)
@Import(OrderRepositoryAdapter.class)
class OrderRepositoryAdapterIT {

    @Container
    static PostgreSQLContainer<?> pg = new PostgreSQLContainer<>("postgres:16-alpine");

    @DynamicPropertySource
    static void datasource(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url", pg::getJdbcUrl);
        r.add("spring.datasource.username", pg::getUsername);
        r.add("spring.datasource.password", pg::getPassword);
        r.add("spring.jpa.hibernate.ddl-auto", () -> "create-drop");
    }

    @Autowired OrderRepositoryAdapter repo;

    private static Order newOrder() {
        return Order.place(new CustomerId(1),
                List.of(new LineQuote("SKU-100", 2, Money.of("100.00"), Rate.ZERO, Money.of("200.00"), Rate.of("0.10"))),
                Rate.of("0.10"), new ShippingPolicy(Money.of("50.00"), Money.of("5.00")));
    }

    @Test
    void savesAssignsIdAndRoundTrips() {
        Order saved = repo.save(newOrder());
        assertThat(saved.id()).isNotNull();

        Order loaded = repo.findById(saved.id()).orElseThrow();
        assertThat(loaded.customerId().value()).isEqualTo(1L);
        assertThat(loaded.status()).isEqualTo(OrderStatus.CREATED);
        assertThat(loaded.total()).isEqualTo(saved.total());
        assertThat(loaded.lines()).hasSize(1);
        assertThat(loaded.lines().get(0).sku()).isEqualTo("SKU-100");
    }

    @Test
    void secondSaveWithReservationDoesNotDuplicateLines() {
        Order order = repo.save(newOrder());       // CREATED
        order.assignReservation("SKU-100", 77L);
        order.confirm();
        repo.save(order);                           // CONFIRMED + reservation

        Order loaded = repo.findById(order.id()).orElseThrow();
        assertThat(loaded.lines()).hasSize(1);      // not duplicated
        assertThat(loaded.status()).isEqualTo(OrderStatus.CONFIRMED);
        assertThat(loaded.lines().get(0).reservationId()).isEqualTo(77L);
        assertThat(loaded.reservationIds()).containsExactly(77L);
    }

    @Test
    void deleteRemovesOrder() {
        Order order = repo.save(newOrder());
        repo.delete(order);
        assertThat(repo.findById(order.id())).isEmpty();
    }
}
