package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.Sku;
import com.erp.inventory.domain.model.StockItem;
import com.erp.inventory.domain.port.StockItems;
import org.springframework.stereotype.Repository;

import java.util.List;
import java.util.Optional;

/** Adapter implementing {@link StockItems}; {@link #findForUpdate} takes the row lock. */
@Repository
public class StockItemsAdapter implements StockItems {

    private final StockJpaRepo repo;

    StockItemsAdapter(StockJpaRepo repo) { this.repo = repo; }

    @Override public Optional<StockItem> findBySku(Sku sku) { return repo.findBySku(sku.value()).map(this::toDomain); }

    @Override public Optional<StockItem> findForUpdate(Sku sku) {
        return repo.findWithLockBySku(sku.value()).map(this::toDomain);
    }

    @Override public StockItem save(StockItem item) {
        JpaStockItem e = item.id() == null ? new JpaStockItem()
                : repo.findById(item.id()).orElseGet(JpaStockItem::new);
        e.sku = item.sku().value();
        e.quantity = item.quantity();
        e.reserved = item.reserved();
        e.warehouse = item.warehouse();
        e.reorderThreshold = item.reorderThreshold();
        JpaStockItem saved = repo.save(e);
        item.assignId(saved.id);
        return item;
    }

    @Override public List<StockItem> findAll() { return repo.findAll().stream().map(this::toDomain).toList(); }

    private StockItem toDomain(JpaStockItem e) {
        return StockItem.rehydrate(e.id, new Sku(e.sku), e.quantity, e.reserved, e.warehouse, e.reorderThreshold);
    }
}
