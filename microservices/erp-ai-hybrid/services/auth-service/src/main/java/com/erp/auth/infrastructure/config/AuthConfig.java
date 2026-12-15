package com.erp.auth.infrastructure.config;

import com.erp.auth.application.AuthService;
import com.erp.auth.domain.port.PasswordHasher;
import com.erp.auth.domain.port.TokenIssuer;
import com.erp.auth.domain.port.Users;
import com.erp.auth.infrastructure.AuthUseCases;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.ApplicationRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/** Composition root — wires the auth service and seeds the operator account on startup. */
@Configuration
public class AuthConfig {

    @Bean
    AuthService authService(Users users, PasswordHasher hasher, TokenIssuer tokens) {
        return new AuthService(users, hasher, tokens);
    }

    /** Idempotently create the seed operator account after startup (for the seed script / benchmarks). */
    @Bean
    ApplicationRunner seedUser(AuthUseCases useCases,
                               @Value("${auth.seed-user}") String user,
                               @Value("${auth.seed-password}") String password) {
        return args -> useCases.ensureSeedUser(user, password, "ADMIN");
    }
}
