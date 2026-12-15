package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.*;
import com.erp.inventory.domain.port.PhysicalInventoryDocuments;
import org.springframework.stereotype.Repository;

import java.util.List;
import java.util.Optional;

/** Adapter implementing {@link PhysicalInventoryDocuments}. */
@Repository
public class PhysicalInventoryAdapter implements PhysicalInventoryDocuments {

    private final PhysicalInventoryJpaRepo repo;

    PhysicalInventoryAdapter(PhysicalInventoryJpaRepo repo) { this.repo = repo; }

    @Override public PhysicalInventoryDocument save(PhysicalInventoryDocument document) {
        JpaPhysicalInventory e = document.id() == null ? new JpaPhysicalInventory()
                : repo.findById(document.id()).orElseGet(JpaPhysicalInventory::new);
        StockSegmentKey key = document.segment();
        e.number = document.number().value();
        e.sku = key.sku().value();
        e.plant = key.plant().code();
        e.storageLocation = key.location().code();
        e.bin = key.bin().code();
        e.batch = SegmentColumns.batch(key);
        e.stockType = key.stockType();
        e.bookQuantity = document.bookQuantity().amount();
        e.countedQuantity = document.countedQuantity().map(Quantity::amount).orElse(null);
        e.uom = document.bookQuantity().uom().code();
        e.reason = document.reason().value();
        e.sourceClass = document.sourceClass();
        e.decisionId = document.decisionId().orElse(null);
        e.openedBy = document.openedBy();
        e.openedAt = document.openedAt();
        e.status = document.status();
        e.countedBy = document.countedBy().orElse(null);
        e.countedAt = document.countedAt().orElse(null);
        e.differenceDocument = document.differenceDocument().map(DocumentNumber::value).orElse(null);
        JpaPhysicalInventory saved = repo.save(e);
        document.assignId(saved.id);
        return document;
    }

    @Override public Optional<PhysicalInventoryDocument> byNumber(DocumentNumber number) {
        return repo.findByNumber(number.value()).map(this::toDomain);
    }

    @Override public List<PhysicalInventoryDocument> openFor(StockSegmentKey segment) {
        return repo.findBySegmentAndStatus(segment.sku().value(), segment.plant().code(),
                        segment.location().code(), segment.bin().code(), SegmentColumns.batch(segment),
                        segment.stockType(), PhysicalInventoryStatus.OPEN)
                .stream().map(this::toDomain).toList();
    }

    private PhysicalInventoryDocument toDomain(JpaPhysicalInventory e) {
        UnitOfMeasure uom = new UnitOfMeasure(e.uom);
        return PhysicalInventoryDocument.rehydrate(e.id, new DocumentNumber(e.number),
                SegmentColumns.toKey(e.sku, e.plant, e.storageLocation, e.bin, e.batch, e.stockType),
                new Quantity(e.bookQuantity, uom), new ReasonCode(e.reason), e.sourceClass, e.decisionId,
                e.openedBy, e.openedAt, e.status,
                e.countedQuantity == null ? null : new Quantity(e.countedQuantity, uom),
                e.countedBy, e.countedAt,
                e.differenceDocument == null ? null : new DocumentNumber(e.differenceDocument));
    }
}
