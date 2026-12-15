package com.erp.order.infrastructure.persistence;

import org.springframework.data.jpa.repository.JpaRepository;

/** Spring Data JPA repository — the raw persistence mechanism behind the adapter. */
public interface SpringDataOrderRepo extends JpaRepository<JpaOrderEntity, Long> {
}
