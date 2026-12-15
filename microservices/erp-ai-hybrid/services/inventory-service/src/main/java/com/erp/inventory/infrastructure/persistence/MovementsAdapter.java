package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.Sku;
import com.erp.inventory.domain.model.StockMovement;
import com.erp.inventory.domain.port.Movements;
import org.springframework.stereotype.Repository;

import java.util.List;

@Repository
public class MovementsAdapter implements Movements {

    private final MovementJpaRepo repo;

    MovementsAdapter(MovementJpaRepo repo) { this.repo = repo; }

    @Override public StockMovement append(StockMovement m) {
        JpaStockMovement e = new JpaStockMovement();
        e.sku = m.sku().value();
        e.quantity = m.quantity();
        e.type = m.type().name();
        e.refId = m.refId();
        e.at = m.at();
        JpaStockMovement saved = repo.save(e);
        m.assignId(saved.id);
        return m;
    }

    @Override public List<StockMovement> findBySkuNewestFirst(Sku sku) {
        return repo.findBySkuOrderByAtDesc(sku.value()).stream().map(this::toDomain).toList();
    }

    private StockMovement toDomain(JpaStockMovement e) {
        return StockMovement.rehydrate(e.id, new Sku(e.sku), e.quantity,
                StockMovement.Type.valueOf(e.type), e.refId, e.at);
    }
}
