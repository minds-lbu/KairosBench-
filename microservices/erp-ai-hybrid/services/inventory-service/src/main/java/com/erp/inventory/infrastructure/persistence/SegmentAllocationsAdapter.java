package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.Quantity;
import com.erp.inventory.domain.model.SegmentHold;
import com.erp.inventory.domain.model.StockSegmentKey;
import com.erp.inventory.domain.model.UnitOfMeasure;
import com.erp.inventory.domain.port.SegmentAllocations;
import org.springframework.stereotype.Repository;

import java.util.List;

/** Adapter implementing {@link SegmentAllocations}. */
@Repository
public class SegmentAllocationsAdapter implements SegmentAllocations {

    private final SegmentAllocationJpaRepo repo;

    SegmentAllocationsAdapter(SegmentAllocationJpaRepo repo) { this.repo = repo; }

    @Override public void save(long reservationId, List<SegmentHold> holds) {
        for (SegmentHold hold : holds) {
            JpaSegmentAllocation e = new JpaSegmentAllocation();
            StockSegmentKey key = hold.segment();
            e.reservationId = reservationId;
            e.sku = key.sku().value();
            e.plant = key.plant().code();
            e.storageLocation = key.location().code();
            e.bin = key.bin().code();
            e.batch = SegmentColumns.batch(key);
            e.stockType = key.stockType();
            e.quantity = hold.quantity().amount();
            e.uom = hold.quantity().uom().code();
            repo.save(e);
        }
    }

    @Override public List<SegmentHold> forReservation(long reservationId) {
        return repo.findByReservationIdOrderByIdAsc(reservationId).stream()
                .map(e -> new SegmentHold(
                        SegmentColumns.toKey(e.sku, e.plant, e.storageLocation, e.bin, e.batch, e.stockType),
                        new Quantity(e.quantity, new UnitOfMeasure(e.uom))))
                .toList();
    }

    @Override public void delete(long reservationId) {
        repo.deleteByReservationId(reservationId);
    }
}
