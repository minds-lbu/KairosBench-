package com.erp.auth.infrastructure.persistence;

import jakarta.persistence.*;

/** JPA persistence model for a user account (schema unchanged). */
@Entity
@Table(name = "users")
public class JpaUser {
    @Id @GeneratedValue(strategy = GenerationType.IDENTITY)
    Long id;
    @Column(unique = true, nullable = false) String username;
    @Column(nullable = false) String passwordHash;
    String roles;   // comma-separated

    public JpaUser() {}
}
