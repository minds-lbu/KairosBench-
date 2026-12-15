package com.erp.inventory.application;

import com.erp.inventory.domain.model.*;
import com.erp.inventory.domain.port.SegmentAllocations;
import com.erp.inventory.domain.port.StockSegments;

import java.time.Clock;
import java.time.LocalDate;
import java.util.List;

/**
 * The {@code ERP_DEPTH=full} half of the stock use cases, kept in one place so
 * {@link InventoryService} carries a single optional collaborator rather than five.
 *
 * <p>Under {@code full}, the segment model is authoritative for <em>where</em> stock is
 * and every change to <em>how much</em> travels as a posted material document. The flat
 * {@code StockItem} is maintained alongside as the roll-up the unchanged {@code /stock}
 * contract reads from — so switching depth changes what happens inside the service, not
 * what a caller sees.
 */
public class FullDepthStock {

    static final ReasonCode UPSERT = new ReasonCode("STOCK-UPSERT");
    static final ReasonCode SHIPMENT = new ReasonCode("SHIPMENT");

    private final PostGoodsMovement posting;
    private final ReserveFromSegments reservations;
    private final SegmentAllocations allocations;
    private final StockSegments segments;
    private final StockLocationDefaults defaults;
    private final Clock clock;

    public FullDepthStock(PostGoodsMovement posting, ReserveFromSegments reservations,
                          SegmentAllocations allocations, StockSegments segments,
                          StockLocationDefaults defaults, Clock clock) {
        this.posting = posting;
        this.reservations = reservations;
        this.allocations = allocations;
        this.segments = segments;
        this.defaults = defaults;
        this.clock = clock;
    }

    public StockLocationDefaults defaults() { return defaults; }

    /**
     * Bring the default segment to {@code units} with a posted document, so an admin
     * upsert lands in the ledger like everything else instead of overwriting a number.
     */
    public void syncOnHand(Sku sku, int units) {
        StockSegmentKey key = defaults.defaultSegment(sku);
        Quantity target = defaults.quantity(units);
        Quantity current = segments.find(key).map(StockSegment::onHand)
                .orElse(Quantity.zero(defaults.uom()));
        if (current.equals(target)) return;

        boolean increase = current.isLessThan(target);
        Quantity delta = increase ? target.minus(current) : current.minus(target);
        posting.post(new GoodsMovement(
                increase ? MovementType.PI_SURPLUS : MovementType.PI_LOSS,
                SourceClass.MANUAL, UPSERT, "erp-admin", null,
                List.of(new MaterialDocumentLine(key, delta,
                        increase ? DebitCredit.DEBIT : DebitCredit.CREDIT))));
    }

    /** Resolve a reservation to bins and batches, hold them, and record the allocation. */
    public void allocate(long reservationId, Sku sku, int units) {
        List<SegmentHold> holds = reservations.allocate(sku, defaults.plant(),
                defaults.quantity(units), today());
        allocations.save(reservationId, holds);
    }

    /** Return the exact units to the exact segments they were held in. */
    public void releaseAllocation(long reservationId) {
        reservations.release(allocations.forReservation(reservationId));
        allocations.delete(reservationId);
    }

    /**
     * Ship: clear the holds and post the goods issue that actually removes the stock.
     * The two are separate steps because a hold and an issue are different facts — and
     * doing both inside {@code commitHold} would take the units out twice.
     */
    public void commitAllocation(long reservationId) {
        List<SegmentHold> holds = allocations.forReservation(reservationId);
        if (!holds.isEmpty()) {
            posting.post(new GoodsMovement(MovementType.GOODS_ISSUE, SourceClass.A, SHIPMENT,
                    "order-service", null,
                    holds.stream().map(h -> new MaterialDocumentLine(h.segment(), h.quantity(),
                            DebitCredit.CREDIT)).toList()));
        }
        reservations.commit(holds);
        allocations.delete(reservationId);
    }

    /** Available-to-promise across every bin, batch and condition in the default plant. */
    public StockPosition position(Sku sku) {
        return StockPosition.of(sku, defaults.plant(),
                segments.findBySkuAndPlant(sku, defaults.plant()), defaults.uom());
    }

    private LocalDate today() { return LocalDate.ofInstant(clock.instant(), clock.getZone()); }
}
