package com.erp.customer.infrastructure.persistence;

import jakarta.persistence.LockModeType;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;

import java.util.Optional;

interface CustomerJpaRepo extends JpaRepository<JpaCustomer, Long> {
    @Lock(LockModeType.PESSIMISTIC_WRITE)
    Optional<JpaCustomer> findWithLockById(Long id);
}
