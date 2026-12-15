package com.erp.inventory.application;

import com.erp.inventory.domain.model.*;
import com.erp.inventory.domain.port.*;

import java.time.Duration;
import java.time.Instant;
import java.util.List;

/**
 * Application service for inventory use cases. Framework-light: it coordinates
 * the {@link StockItem} and {@link Reservation} aggregates + the ledger within a
 * single locked transaction (owned by the infrastructure facade). The pessimistic
 * lock on the stock item is the no-oversell consistency mechanism — a deliberate
 * single-transaction span across two aggregates inside one bounded context.
 */
public class InventoryService {

    private final StockItems stock;
    private final Reservations reservations;
    private final Movements ledger;
    private final Duration reservationTtl;
    private final FullDepthStock deep;      // null under ERP_DEPTH=thin

    public InventoryService(StockItems stock, Reservations reservations, Movements ledger, Duration reservationTtl) {
        this(stock, reservations, ledger, reservationTtl, null);
    }

    /**
     * @param deep the {@code ERP_DEPTH=full} collaborator, or {@code null} for the thin
     *             path. Null rather than a no-op implementation on purpose: every call
     *             site below reads as "and, if the deep model is switched on, also…",
     *             which is exactly the semantics the experimental factor has.
     */
    public InventoryService(StockItems stock, Reservations reservations, Movements ledger,
                            Duration reservationTtl, FullDepthStock deep) {
        this.stock = stock;
        this.reservations = reservations;
        this.ledger = ledger;
        this.reservationTtl = reservationTtl;
        this.deep = deep;
    }

    private boolean isFullDepth() { return deep != null; }

    /** Available-to-promise across bins, batches and conditions; empty under thin depth. */
    public java.util.Optional<StockPosition> position(String sku) {
        return isFullDepth() ? java.util.Optional.of(deep.position(new Sku(sku))) : java.util.Optional.empty();
    }

    public record ReserveResult(Reservation reservation, int remainingAvailable) {}
    public record TransitionResult(Reservation reservation, int available, int onHand) {}

    public StockItem upsert(String sku, int quantity, String warehouse, Integer reorderThreshold) {
        Sku s = new Sku(sku);
        StockItem item = stock.findBySku(s).orElseGet(() -> StockItem.create(s, 0));
        item.setOnHand(quantity);
        item.configure(warehouse, reorderThreshold);
        StockItem saved = stock.save(item);
        if (isFullDepth()) deep.syncOnHand(s, quantity);     // the ledger records the correction too
        return saved;
    }

    public StockItem get(String sku) { return requireStock(new Sku(sku)); }

    public List<StockItem> all() { return stock.findAll(); }

    /** HOLD units under a TTL; throws InsufficientStock (→409) when short. */
    public ReserveResult reserve(String sku, int quantity, String orderId) {
        Sku s = new Sku(sku);
        StockItem item = stock.findForUpdate(s).orElseThrow(() -> new StockNotFound(sku));
        item.hold(quantity);                      // invariant enforced here
        stock.save(item);

        Reservation r = reservations.save(Reservation.hold(s, quantity, orderId, reservationTtl));
        // Under full depth the allocation resolves bins and batches; a shortfall here
        // throws and the surrounding transaction rolls the hold above back out.
        if (isFullDepth()) deep.allocate(r.id(), s, quantity);
        ledger.append(StockMovement.of(s, quantity, StockMovement.Type.RESERVE, String.valueOf(r.id())));
        return new ReserveResult(r, item.available());
    }

    /** Return a held reservation to available stock (cancellation). */
    public TransitionResult release(long reservationId) {
        if (isFullDepth()) deep.releaseAllocation(reservationId);
        return transition(reservationId, StockMovement.Type.RELEASE, (item, r) -> {
            r.release();
            item.release(r.quantity());
        });
    }

    /** Finalise a hold: on-hand leaves (shipment). */
    public TransitionResult commit(long reservationId) {
        if (isFullDepth()) deep.commitAllocation(reservationId);   // posts the goods issue
        return transition(reservationId, StockMovement.Type.COMMIT, (item, r) -> {
            r.commit();
            item.commit(r.quantity());
        });
    }

    public List<StockMovement> ledger(String sku) { return ledger.findBySkuNewestFirst(new Sku(sku)); }

    public Reservation reservation(long id) { return requireReservation(id); }

    /** Auto-release holds past their TTL (scheduled sweeper). */
    public int sweepExpired() {
        int swept = 0;
        for (Reservation r : reservations.findHeldExpiredBefore(Instant.now())) {
            if (isFullDepth()) deep.releaseAllocation(r.id());
            stock.findForUpdate(r.sku()).ifPresent(item -> {
                item.release(r.quantity());
                stock.save(item);
                ledger.append(StockMovement.of(r.sku(), r.quantity(), StockMovement.Type.EXPIRE, String.valueOf(r.id())));
            });
            r.expire();
            reservations.save(r);
            swept++;
        }
        return swept;
    }

    private interface Effect { void apply(StockItem item, Reservation r); }

    private TransitionResult transition(long reservationId, StockMovement.Type type, Effect effect) {
        Reservation r = requireReservation(reservationId);
        StockItem item = stock.findForUpdate(r.sku()).orElseThrow(() -> new StockNotFound(r.sku().value()));
        effect.apply(item, r);                    // reservation guard runs first, then stock change
        stock.save(item);
        reservations.save(r);
        ledger.append(StockMovement.of(r.sku(), r.quantity(), type, String.valueOf(reservationId)));
        return new TransitionResult(r, item.available(), item.quantity());
    }

    private StockItem requireStock(Sku sku) {
        return stock.findBySku(sku).orElseThrow(() -> new StockNotFound(sku.value()));
    }

    private Reservation requireReservation(long id) {
        return reservations.findById(id).orElseThrow(() -> new ReservationNotFound(id));
    }
}
