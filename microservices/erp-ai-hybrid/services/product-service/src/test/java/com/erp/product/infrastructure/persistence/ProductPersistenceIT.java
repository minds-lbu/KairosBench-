package com.erp.product.infrastructure.persistence;

import com.erp.product.domain.model.*;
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
@Import(ProductsAdapter.class)
class ProductPersistenceIT {

    @Container
    static PostgreSQLContainer<?> pg = new PostgreSQLContainer<>("postgres:16-alpine");

    @DynamicPropertySource
    static void datasource(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url", pg::getJdbcUrl);
        r.add("spring.datasource.username", pg::getUsername);
        r.add("spring.datasource.password", pg::getPassword);
        r.add("spring.jpa.hibernate.ddl-auto", () -> "create-drop");
    }

    @Autowired ProductsAdapter products;

    @Test
    void roundTripsAndQuotesFromPersistedPrice() {
        products.save(Product.create("SKU-1", "Widget", "d", "tools", Money.of("100.00"), Rate.of("0.08"), true));

        Product loaded = products.findBySku("SKU-1").orElseThrow();
        assertThat(loaded.quote(50).lineSubtotal()).isEqualTo(Money.of("4500.00"));
        assertThat(products.findByCategory("tools")).extracting(Product::sku).containsExactly("SKU-1");
    }
}
