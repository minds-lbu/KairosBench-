package com.erp.auth;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * Auth service — token issuer for the ERP (users with BCrypt passwords; login
 * issues an HS256 JWT that api-gateway validates statelessly).
 *
 * Hexagonal DDD structure:
 *   domain/        — UserAccount aggregate, Username value object, and the
 *                    Users / PasswordHasher / TokenIssuer outbound ports
 *   application/   — register / authenticate / login / validate use cases
 *   infrastructure — web (REST), persistence (JPA), and security adapters
 *                    (BCrypt hasher, JWT issuer) + the startup seeder
 *
 * See the `ddd` / `tdd` skills for the conventions this service follows.
 */
@SpringBootApplication
public class AuthServiceApplication {
    public static void main(String[] args) {
        SpringApplication.run(AuthServiceApplication.class, args);
    }
}
