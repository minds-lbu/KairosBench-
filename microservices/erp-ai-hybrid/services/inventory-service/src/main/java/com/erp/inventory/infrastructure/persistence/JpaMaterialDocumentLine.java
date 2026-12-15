package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.DebitCredit;
import com.erp.inventory.domain.model.StockType;
import jakarta.persistence.*;

import java.math.BigDecimal;

/** One posting line. Quantity is always positive; {@code indicator} carries direction. */
@Entity
@Table(name = "material_document_lines")
public class JpaMaterialDocumentLine {

    @Id @GeneratedValue(strategy = GenerationType.IDENTITY)
    Long id;

    @Column(name = "line_no", nullable = false) int lineNo;

    @Column(nullable = false) String sku;
    @Column(nullable = false) String plant;
    @Column(name = "storage_location", nullable = false) String storageLocation;
    @Column(nullable = false) String bin;
    @Column(nullable = false) String batch = SegmentColumns.NO_BATCH;
    @Enumerated(EnumType.STRING) @Column(name = "stock_type", nullable = false) StockType stockType;

    @Column(nullable = false, precision = 19, scale = 3) BigDecimal quantity;
    @Column(nullable = false) String uom;
    @Enumerated(EnumType.STRING) @Column(nullable = false) DebitCredit indicator;

    public JpaMaterialDocumentLine() {}
}
