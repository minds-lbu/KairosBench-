package com.erp.inventory.support;

import com.erp.inventory.domain.model.*;
import com.erp.inventory.domain.port.*;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.atomic.AtomicLong;

/**
 * In-memory port fakes shared by the application-layer tests.
 *
 * <p>Hand-written rather than mocked: these are stateful collaborators whose
 * <em>behaviour</em> the use cases depend on (a saved segment must come back on the
 * next lookup), and a mock that returns canned values would not catch a use case
 * that forgets to save. Mirrors {@code com.erp.iot.support.Fakes}.
 */
public final class Fakes {

    private Fakes() {}

    public static final class Segments implements StockSegments {
        private final Map<StockSegmentKey, StockSegment> byKey = new LinkedHashMap<>();

        @Override public Optional<StockSegment> find(StockSegmentKey key) {
            return Optional.ofNullable(byKey.get(key));
        }

        @Override public Optional<StockSegment> findForUpdate(StockSegmentKey key) { return find(key); }

        @Override public List<StockSegment> findByBatch(BatchNumber batch) {
            return byKey.values().stream()
                    .filter(s -> s.key().batch().filter(batch::equals).isPresent())
                    .toList();
        }

        @Override public List<StockSegment> findBySkuAndPlant(Sku sku, Plant plant) {
            return byKey.values().stream()
                    .filter(s -> s.key().sku().equals(sku) && s.key().plant().equals(plant))
                    .toList();
        }

        @Override public StockSegment save(StockSegment segment) {
            byKey.put(segment.key(), segment);
            return segment;
        }
    }

    public static final class Documents implements MaterialDocuments {
        private final Map<DocumentNumber, MaterialDocument> byNumber = new LinkedHashMap<>();

        @Override public MaterialDocument save(MaterialDocument document) {
            byNumber.put(document.number(), document);
            return document;
        }

        @Override public Optional<MaterialDocument> byNumber(DocumentNumber number) {
            return Optional.ofNullable(byNumber.get(number));
        }

        public List<MaterialDocument> all() { return List.copyOf(byNumber.values()); }
    }

    public static final class Numbers implements DocumentNumbers {
        private final AtomicLong seq = new AtomicLong(4900000000L);

        @Override public DocumentNumber next() {
            return new DocumentNumber(String.valueOf(seq.incrementAndGet()));
        }
    }

    public static final class BatchStore implements Batches {
        private final Map<BatchNumber, Batch> byNumber = new LinkedHashMap<>();

        @Override public Optional<Batch> byNumber(BatchNumber number) {
            return Optional.ofNullable(byNumber.get(number));
        }

        @Override public List<Batch> findBySku(Sku sku) {
            return byNumber.values().stream().filter(b -> b.sku().equals(sku)).toList();
        }

        @Override public Batch save(Batch batch) {
            byNumber.put(batch.number(), batch);
            return batch;
        }
    }

    public static final class CountStore implements PhysicalInventoryDocuments {
        private final Map<DocumentNumber, PhysicalInventoryDocument> byNumber = new LinkedHashMap<>();

        @Override public PhysicalInventoryDocument save(PhysicalInventoryDocument document) {
            byNumber.put(document.number(), document);
            return document;
        }

        @Override public Optional<PhysicalInventoryDocument> byNumber(DocumentNumber number) {
            return Optional.ofNullable(byNumber.get(number));
        }

        @Override public List<PhysicalInventoryDocument> openFor(StockSegmentKey segment) {
            return byNumber.values().stream()
                    .filter(d -> d.segment().equals(segment))
                    .filter(d -> d.status() == PhysicalInventoryStatus.OPEN)
                    .toList();
        }

        public List<PhysicalInventoryDocument> all() { return List.copyOf(byNumber.values()); }
    }

    public static final class TemperatureLog implements TemperatureHistory {
        private final Map<BatchNumber, List<TemperatureReading>> byBatch = new LinkedHashMap<>();

        public void record(BatchNumber batch, TemperatureReading reading) {
            byBatch.computeIfAbsent(batch, b -> new ArrayList<>()).add(reading);
        }

        @Override public List<TemperatureReading> forBatch(BatchNumber batch, java.time.Instant since) {
            return byBatch.getOrDefault(batch, List.of()).stream()
                    .filter(r -> !r.at().isBefore(since))
                    .toList();
        }
    }
}
