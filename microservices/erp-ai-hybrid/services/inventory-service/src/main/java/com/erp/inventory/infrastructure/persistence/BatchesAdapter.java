package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.Batch;
import com.erp.inventory.domain.model.BatchNumber;
import com.erp.inventory.domain.model.ReasonCode;
import com.erp.inventory.domain.model.Sku;
import com.erp.inventory.domain.port.Batches;
import org.springframework.stereotype.Repository;

import java.util.List;
import java.util.Optional;

/** Adapter implementing {@link Batches}. */
@Repository
public class BatchesAdapter implements Batches {

    private final BatchJpaRepo repo;

    BatchesAdapter(BatchJpaRepo repo) { this.repo = repo; }

    @Override public Optional<Batch> byNumber(BatchNumber number) {
        return repo.findByNumber(number.value()).map(this::toDomain);
    }

    @Override public Batch save(Batch batch) {
        JpaBatch e = batch.id() == null
                ? repo.findByNumber(batch.number().value()).orElseGet(JpaBatch::new)
                : repo.findById(batch.id()).orElseGet(JpaBatch::new);
        e.sku = batch.sku().value();
        e.number = batch.number().value();
        e.manufacturedOn = batch.manufacturedOn();
        e.expiresOn = batch.expiresOn();
        e.status = batch.status();
        e.restrictionReason = batch.restrictionReason().map(ReasonCode::value).orElse(null);
        JpaBatch saved = repo.save(e);
        batch.assignId(saved.id);
        return batch;
    }

    @Override public List<Batch> findBySku(Sku sku) {
        return repo.findBySku(sku.value()).stream().map(this::toDomain).toList();
    }

    private Batch toDomain(JpaBatch e) {
        return Batch.rehydrate(e.id, new Sku(e.sku), new BatchNumber(e.number), e.manufacturedOn,
                e.expiresOn, e.status, e.restrictionReason == null ? null : new ReasonCode(e.restrictionReason));
    }
}
