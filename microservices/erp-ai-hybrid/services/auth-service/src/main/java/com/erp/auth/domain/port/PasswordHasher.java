package com.erp.auth.domain.port;

/** Outbound port for password hashing (BCrypt adapter in infrastructure). */
public interface PasswordHasher {
    String hash(String rawPassword);
    boolean matches(String rawPassword, String passwordHash);
}
