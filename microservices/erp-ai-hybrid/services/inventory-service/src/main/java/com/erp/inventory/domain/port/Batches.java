package com.erp.inventory.domain.port;

import com.erp.inventory.domain.model.Batch;
import com.erp.inventory.domain.model.BatchNumber;
import com.erp.inventory.domain.model.Sku;

import java.util.List;
import java.util.Optional;

/** Outbound port for {@link Batch} persistence. */
public interface Batches {
    Optional<Batch> byNumber(BatchNumber number);

    /** Every batch of one material — the candidate set for FEFO allocation. */
    List<Batch> findBySku(Sku sku);

    Batch save(Batch batch);
}
