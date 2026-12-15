package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.*;
import com.erp.inventory.domain.port.StockSegments;
import org.springframework.stereotype.Repository;

import java.util.List;
import java.util.Optional;

/** Adapter implementing {@link StockSegments}; {@link #findForUpdate} takes the row lock. */
@Repository
public class StockSegmentsAdapter implements StockSegments {

    private final StockSegmentJpaRepo repo;

    StockSegmentsAdapter(StockSegmentJpaRepo repo) { this.repo = repo; }

    @Override public Optional<StockSegment> find(StockSegmentKey key) {
        return repo.findByKey(key.sku().value(), key.plant().code(), key.location().code(),
                key.bin().code(), SegmentColumns.batch(key), key.stockType()).map(this::toDomain);
    }

    @Override public Optional<StockSegment> findForUpdate(StockSegmentKey key) {
        return repo.lockByKey(key.sku().value(), key.plant().code(), key.location().code(),
                key.bin().code(), SegmentColumns.batch(key), key.stockType()).map(this::toDomain);
    }

    @Override public List<StockSegment> findByBatch(BatchNumber batch) {
        return repo.findByBatch(batch.value()).stream().map(this::toDomain).toList();
    }

    @Override public StockSegment save(StockSegment segment) {
        JpaStockSegment e = segment.id() == null ? new JpaStockSegment()
                : repo.findById(segment.id()).orElseGet(JpaStockSegment::new);
        StockSegmentKey key = segment.key();
        e.sku = key.sku().value();
        e.plant = key.plant().code();
        e.storageLocation = key.location().code();
        e.bin = key.bin().code();
        e.batch = SegmentColumns.batch(key);
        e.stockType = key.stockType();
        e.onHand = segment.onHand().amount();
        e.reserved = segment.reserved().amount();
        e.uom = segment.onHand().uom().code();
        JpaStockSegment saved = repo.save(e);
        segment.assignId(saved.id);
        return segment;
    }

    /** Every segment for one material in one plant — the input to a stock position. */
    public List<StockSegment> findBySkuAndPlant(Sku sku, Plant plant) {
        return repo.findBySkuAndPlant(sku.value(), plant.code()).stream().map(this::toDomain).toList();
    }

    private StockSegment toDomain(JpaStockSegment e) {
        UnitOfMeasure uom = new UnitOfMeasure(e.uom);
        return StockSegment.rehydrate(e.id,
                SegmentColumns.toKey(e.sku, e.plant, e.storageLocation, e.bin, e.batch, e.stockType),
                new Quantity(e.onHand, uom), new Quantity(e.reserved, uom));
    }
}
