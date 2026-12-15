package com.erp.product.infrastructure.persistence;

import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;

interface ProductJpaRepo extends JpaRepository<JpaProduct, String> {
    List<JpaProduct> findByCategory(String category);
}
