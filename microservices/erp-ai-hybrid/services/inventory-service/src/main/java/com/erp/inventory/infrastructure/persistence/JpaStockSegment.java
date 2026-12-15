package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.StockType;
import jakarta.persistence.*;

import java.math.BigDecimal;

/**
 * The stock projection. Unique on the full segment key — what, where, which batch,
 * in what condition — so one physical position can never be represented twice.
 */
@Entity
@Table(name = "stock_segments", uniqueConstraints = @UniqueConstraint(
        name = "uk_stock_segment",
        columnNames = {"sku", "plant", "storage_location", "bin", "batch", "stock_type"}))
public class JpaStockSegment {

    @Id @GeneratedValue(strategy = GenerationType.IDENTITY)
    Long id;

    @Column(nullable = false) String sku;
    @Column(nullable = false) String plant;
    @Column(name = "storage_location", nullable = false) String storageLocation;
    @Column(nullable = false) String bin;
    @Column(nullable = false) String batch = SegmentColumns.NO_BATCH;
    @Enumerated(EnumType.STRING) @Column(name = "stock_type", nullable = false) StockType stockType;

    @Column(name = "on_hand", nullable = false, precision = 19, scale = 3) BigDecimal onHand = BigDecimal.ZERO;
    @Column(nullable = false, precision = 19, scale = 3) BigDecimal reserved = BigDecimal.ZERO;
    @Column(nullable = false) String uom;

    public JpaStockSegment() {}
}
