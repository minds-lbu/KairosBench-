package com.erp.customer.infrastructure.persistence;

import com.erp.customer.domain.model.*;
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

import static org.assertj.core.api.Assertions.assertThat;

/** Persistence integration test against real Postgres (Testcontainers). */
@Testcontainers
@DataJpaTest
@AutoConfigureTestDatabase(replace = AutoConfigureTestDatabase.Replace.NONE)
@Import(CustomersAdapter.class)
class CustomerPersistenceIT {

    @Container
    static PostgreSQLContainer<?> pg = new PostgreSQLContainer<>("postgres:16-alpine");

    @DynamicPropertySource
    static void datasource(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url", pg::getJdbcUrl);
        r.add("spring.datasource.username", pg::getUsername);
        r.add("spring.datasource.password", pg::getPassword);
        r.add("spring.jpa.hibernate.ddl-auto", () -> "create-drop");
    }

    @Autowired CustomersAdapter customers;

    @Test
    void creditLineRoundTrips() {
        Customer saved = customers.save(Customer.register("Ada", "ada@x.io", Tier.SILVER, Money.of("500.00")));
        assertThat(saved.id()).isNotNull();

        Customer loaded = customers.findById(saved.id()).orElseThrow();
        loaded.charge(Money.of("120.00"));
        customers.save(loaded);

        Customer reloaded = customers.findForUpdate(saved.id()).orElseThrow();
        assertThat(reloaded.tier()).isEqualTo(Tier.SILVER);
        assertThat(reloaded.availableCredit()).isEqualTo(Money.of("380.00"));
    }
}
