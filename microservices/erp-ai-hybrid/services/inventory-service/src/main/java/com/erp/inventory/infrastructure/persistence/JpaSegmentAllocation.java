package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.StockType;
import jakarta.persistence.*;

import java.math.BigDecimal;

/** Which segments a reservation drew from, so release and shipment hit the same ones. */
@Entity
@Table(name = "segment_allocations",
        indexes = @Index(name = "ix_alloc_reservation", columnList = "reservation_id"))
public class JpaSegmentAllocation {

    @Id @GeneratedValue(strategy = GenerationType.IDENTITY)
    Long id;

    @Column(name = "reservation_id", nullable = false) long reservationId;

    @Column(nullable = false) String sku;
    @Column(nullable = false) String plant;
    @Column(name = "storage_location", nullable = false) String storageLocation;
    @Column(nullable = false) String bin;
    @Column(nullable = false) String batch = SegmentColumns.NO_BATCH;
    @Enumerated(EnumType.STRING) @Column(name = "stock_type", nullable = false) StockType stockType;

    @Column(nullable = false, precision = 19, scale = 3) BigDecimal quantity;
    @Column(nullable = false) String uom;

    public JpaSegmentAllocation() {}
}
