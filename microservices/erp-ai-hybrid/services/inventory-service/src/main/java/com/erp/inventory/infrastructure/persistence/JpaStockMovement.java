package com.erp.inventory.infrastructure.persistence;

import jakarta.persistence.*;

import java.time.Instant;

@Entity
@Table(name = "stock_movements")
public class JpaStockMovement {
    @Id @GeneratedValue(strategy = GenerationType.IDENTITY)
    Long id;
    String sku;
    int quantity;
    String type;      // RESERVE | RELEASE | COMMIT | EXPIRE | RESTOCK
    String refId;
    Instant at;

    public JpaStockMovement() {}
}
