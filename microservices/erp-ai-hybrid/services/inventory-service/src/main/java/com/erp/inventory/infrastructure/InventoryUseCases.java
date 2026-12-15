package com.erp.inventory.infrastructure;

import com.erp.inventory.application.InventoryService;
import com.erp.inventory.domain.model.Reservation;
import com.erp.inventory.domain.model.StockItem;
import com.erp.inventory.domain.model.StockMovement;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

/**
 * Transactional facade over the framework-light {@link InventoryService}. Each
 * write is a single transaction; the pessimistic lock taken inside
 * {@code reserve/release/commit/sweepExpired} requires it.
 */
@Service
public class InventoryUseCases {

    private final InventoryService svc;

    public InventoryUseCases(InventoryService svc) { this.svc = svc; }

    @Transactional
    public StockItem upsert(String sku, int qty, String warehouse, Integer reorderThreshold) {
        return svc.upsert(sku, qty, warehouse, reorderThreshold);
    }

    @Transactional
    public InventoryService.ReserveResult reserve(String sku, int qty, String orderId) {
        return svc.reserve(sku, qty, orderId);
    }

    @Transactional
    public InventoryService.TransitionResult release(long reservationId) { return svc.release(reservationId); }

    @Transactional
    public InventoryService.TransitionResult commit(long reservationId) { return svc.commit(reservationId); }

    @Transactional
    public int sweepExpired() { return svc.sweepExpired(); }

    @Transactional(readOnly = true)
    public StockItem get(String sku) { return svc.get(sku); }

    @Transactional(readOnly = true)
    public List<StockItem> all() { return svc.all(); }

    @Transactional(readOnly = true)
    public Reservation reservation(long id) { return svc.reservation(id); }

    @Transactional(readOnly = true)
    public List<StockMovement> ledger(String sku) { return svc.ledger(sku); }
}
