package com.erp.inventory.infrastructure.persistence;

import jakarta.persistence.*;

/** JPA persistence model for a stock item (schema unchanged from the original). */
@Entity
@Table(name = "stock_items")
public class JpaStockItem {
    @Id @GeneratedValue(strategy = GenerationType.IDENTITY)
    Long id;
    @Column(unique = true, nullable = false) String sku;
    int quantity;
    int reserved;
    String warehouse = "MAIN";
    int reorderThreshold = 0;

    public JpaStockItem() {}
}
