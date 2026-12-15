package com.erp.auth.infrastructure.persistence;

import com.erp.auth.domain.model.UserAccount;
import com.erp.auth.domain.model.Username;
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
@Import(UsersAdapter.class)
class UserPersistenceIT {

    @Container
    static PostgreSQLContainer<?> pg = new PostgreSQLContainer<>("postgres:16-alpine");

    @DynamicPropertySource
    static void datasource(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url", pg::getJdbcUrl);
        r.add("spring.datasource.username", pg::getUsername);
        r.add("spring.datasource.password", pg::getPassword);
        r.add("spring.jpa.hibernate.ddl-auto", () -> "create-drop");
    }

    @Autowired UsersAdapter users;

    @Test
    void userRoundTripsByUsername() {
        users.save(UserAccount.register(new Username("ada"), "H:secret", "ADMIN"));
        UserAccount loaded = users.findByUsername(new Username("ada")).orElseThrow();
        assertThat(loaded.id()).isNotNull();
        assertThat(loaded.passwordHash()).isEqualTo("H:secret");
        assertThat(loaded.roles()).isEqualTo("ADMIN");
    }
}
