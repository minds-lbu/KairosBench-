package com.erp.inventory.domain.port;

import com.erp.inventory.domain.model.DocumentNumber;
import com.erp.inventory.domain.model.PhysicalInventoryDocument;
import com.erp.inventory.domain.model.StockSegmentKey;

import java.util.List;
import java.util.Optional;

/** Outbound port for count documents. */
public interface PhysicalInventoryDocuments {
    PhysicalInventoryDocument save(PhysicalInventoryDocument document);
    Optional<PhysicalInventoryDocument> byNumber(DocumentNumber number);
    List<PhysicalInventoryDocument> openFor(StockSegmentKey segment);
}
