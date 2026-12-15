package com.erp.product.infrastructure.persistence;

import jakarta.persistence.*;

import java.math.BigDecimal;

/** JPA persistence model for a catalog product (schema unchanged). */
@Entity
@Table(name = "products")
public class JpaProduct {
    @Id
    String sku;
    String name;
    @Column(length = 512) String description;
    String category;
    BigDecimal price;
    BigDecimal taxRate = new BigDecimal("0.08");
    boolean active = true;

    public JpaProduct() {}
}
