package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.PhysicalInventoryStatus;
import com.erp.inventory.domain.model.SourceClass;
import com.erp.inventory.domain.model.StockType;
import jakarta.persistence.*;

import java.math.BigDecimal;
import java.time.Instant;

/** A recount raised against one segment, with the book figure frozen at open time. */
@Entity
@Table(name = "physical_inventory_documents",
        indexes = @Index(name = "ix_pi_number", columnList = "doc_number", unique = true))
public class JpaPhysicalInventory {

    @Id @GeneratedValue(strategy = GenerationType.IDENTITY)
    Long id;

    @Column(name = "doc_number", nullable = false) String number;

    @Column(nullable = false) String sku;
    @Column(nullable = false) String plant;
    @Column(name = "storage_location", nullable = false) String storageLocation;
    @Column(nullable = false) String bin;
    @Column(nullable = false) String batch = SegmentColumns.NO_BATCH;
    @Enumerated(EnumType.STRING) @Column(name = "stock_type", nullable = false) StockType stockType;

    @Column(name = "book_quantity", nullable = false, precision = 19, scale = 3) BigDecimal bookQuantity;
    @Column(name = "counted_quantity", precision = 19, scale = 3) BigDecimal countedQuantity;
    @Column(nullable = false) String uom;

    @Column(nullable = false) String reason;
    @Enumerated(EnumType.STRING) @Column(name = "source_class", nullable = false) SourceClass sourceClass;
    @Column(name = "decision_id") String decisionId;
    @Column(name = "opened_by", nullable = false) String openedBy;
    @Column(name = "opened_at", nullable = false) Instant openedAt;
    @Enumerated(EnumType.STRING) @Column(nullable = false) PhysicalInventoryStatus status;
    @Column(name = "counted_by") String countedBy;
    @Column(name = "counted_at") Instant countedAt;
    @Column(name = "difference_document") String differenceDocument;

    public JpaPhysicalInventory() {}
}
