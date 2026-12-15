package com.erp.inventory.infrastructure;

import com.erp.inventory.application.*;
import com.erp.inventory.domain.model.*;
import com.erp.inventory.domain.port.Batches;
import com.erp.inventory.domain.port.StockSegments;
import com.erp.inventory.infrastructure.memory.InMemoryTemperatureHistory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.List;
import java.util.Optional;

/**
 * Transactional facade over the Phase-5 ledger use cases, alongside
 * {@link InventoryUseCases}.
 *
 * <p>Kept separate from the flat-stock facade because these paths exist only under
 * {@code ERP_DEPTH=full}: mixing them into one class would make the boundary between the
 * two depths a matter of reading method bodies rather than of which service you called.
 */
@Service
public class LedgerUseCases {

    private final PostGoodsMovement posting;
    private final CountStock counting;
    private final AssessColdChain coldChain;
    private final StockSegments segments;
    private final Batches batches;
    private final InMemoryTemperatureHistory temperatures;
    private final StockLocationDefaults defaults;
    private final InventoryService inventory;

    public LedgerUseCases(PostGoodsMovement posting, CountStock counting, AssessColdChain coldChain,
                          StockSegments segments, Batches batches, InMemoryTemperatureHistory temperatures,
                          StockLocationDefaults defaults, InventoryService inventory) {
        this.posting = posting;
        this.counting = counting;
        this.coldChain = coldChain;
        this.segments = segments;
        this.batches = batches;
        this.temperatures = temperatures;
        this.defaults = defaults;
        this.inventory = inventory;
    }

    public StockLocationDefaults defaults() { return defaults; }

    // ---- movements ------------------------------------------------------

    @Transactional
    public MaterialDocument post(GoodsMovement movement) { return posting.post(movement); }

    @Transactional
    public MaterialDocument reverse(DocumentNumber number, String by) { return posting.reverse(number, by); }

    // ---- counts ---------------------------------------------------------

    @Transactional
    public PhysicalInventoryDocument openCount(StockSegmentKey segment, ReasonCode reason,
                                               SourceClass sourceClass, String decisionId, String by) {
        return counting.open(segment, reason, sourceClass, decisionId, by);
    }

    @Transactional
    public PhysicalInventoryDocument recordCount(DocumentNumber number, Quantity counted, String by) {
        return counting.recordCount(number, counted, by);
    }

    // ---- batches and cold chain -----------------------------------------

    @Transactional
    public Batch createBatch(Sku sku, BatchNumber number, LocalDate manufacturedOn, LocalDate expiresOn) {
        return batches.save(Batch.create(sku, number, manufacturedOn, expiresOn));
    }

    @Transactional(readOnly = true)
    public Batch batch(BatchNumber number) {
        return batches.byNumber(number).orElseThrow(() -> new BatchNotFound(number));
    }

    /** Probe samples land in memory, not the database — see {@link InMemoryTemperatureHistory}. */
    public int recordTemperature(BatchNumber batch, TemperatureReading reading) {
        temperatures.record(batch, reading);
        return temperatures.size(batch);
    }

    @Transactional
    public ColdChainOutcome assessColdChain(BatchNumber batch, String by) {
        return coldChain.assess(batch, by);
    }

    @Transactional
    public ColdChainOutcome releaseBatch(BatchNumber batch, String by) {
        return coldChain.release(batch, by);
    }

    // ---- reads ----------------------------------------------------------

    @Transactional(readOnly = true)
    public Optional<StockPosition> position(String sku) { return inventory.position(sku); }

    @Transactional(readOnly = true)
    public List<StockSegment> segmentsOf(Sku sku) {
        return segments.findBySkuAndPlant(sku, defaults.plant());
    }

    @Transactional(readOnly = true)
    public List<Batch> batchesOf(Sku sku) { return batches.findBySku(sku); }
}
