package com.erp.auth.infrastructure.persistence;

import org.springframework.data.jpa.repository.JpaRepository;

import java.util.Optional;

interface UserJpaRepo extends JpaRepository<JpaUser, Long> {
    Optional<JpaUser> findByUsername(String username);
}
