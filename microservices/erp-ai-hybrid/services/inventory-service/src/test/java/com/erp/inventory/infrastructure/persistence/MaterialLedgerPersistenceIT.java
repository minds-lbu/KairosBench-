package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.*;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.jdbc.AutoConfigureTestDatabase;
import org.springframework.boot.test.autoconfigure.orm.jpa.DataJpaTest;
import org.springframework.boot.test.autoconfigure.orm.jpa.TestEntityManager;
import org.springframework.context.annotation.Import;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;

import java.time.Instant;
import java.time.LocalDate;
import java.util.List;

import static org.assertj.core.api.Assertions.*;

/**
 * Persistence integration test for the Phase-5 ledger model against real Postgres.
 *
 * <p>H2 is not used deliberately: the segment uniqueness rule depends on Postgres
 * treating an empty-string batch as a value (see {@link SegmentColumns}), and on
 * {@code numeric(19,3)} preserving quantity scale on the way back. Both are exactly
 * the kind of thing an in-memory database agrees to and production does not.
 */
@Testcontainers
@DataJpaTest
@AutoConfigureTestDatabase(replace = AutoConfigureTestDatabase.Replace.NONE)
@Import({StockSegmentsAdapter.class, MaterialDocumentsAdapter.class, BatchesAdapter.class,
        PhysicalInventoryAdapter.class, DocumentNumbersAdapter.class})
class MaterialLedgerPersistenceIT {

    @Container
    static PostgreSQLContainer<?> pg = new PostgreSQLContainer<>("postgres:16-alpine");

    @DynamicPropertySource
    static void datasource(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url", pg::getJdbcUrl);
        r.add("spring.datasource.username", pg::getUsername);
        r.add("spring.datasource.password", pg::getPassword);
        r.add("spring.jpa.hibernate.ddl-auto", () -> "create-drop");
    }

    private static final Sku SKU = new Sku("SKU-900");
    private static final UnitOfMeasure EA = new UnitOfMeasure("EA");
    private static final Plant PLANT = new Plant("1000");
    private static final StorageLocation SLOC = new StorageLocation(PLANT, "0001");
    private static final StorageBin BIN_A = new StorageBin(SLOC, "A-01");
    private static final StorageBin BIN_B = new StorageBin(SLOC, "B-02");
    private static final BatchNumber B1 = new BatchNumber("B-1");
    private static final Instant NOW = Instant.parse("2026-08-02T10:00:00Z");

    @Autowired StockSegmentsAdapter segments;
    @Autowired MaterialDocumentsAdapter documents;
    @Autowired BatchesAdapter batches;
    @Autowired PhysicalInventoryAdapter counts;
    @Autowired DocumentNumbersAdapter numbers;
    @Autowired TestEntityManager em;

    private static Quantity qty(String amount) { return Quantity.of(amount, EA); }

    private static StockSegmentKey unbatched(StorageBin bin, StockType type) {
        return StockSegmentKey.of(SKU, bin, type);
    }

    // ---- segments -------------------------------------------------------

    @Test
    void aSegmentRoundTripsWithItsQuantitiesAndUnit() {
        StockSegmentKey key = unbatched(BIN_A, StockType.UNRESTRICTED);
        StockSegment s = StockSegment.empty(key, EA);
        s.apply(new SegmentDelta(key, qty("12.5").amount(), EA));
        s.hold(qty("2.25"));
        segments.save(s);
        em.flush();
        em.clear();

        StockSegment loaded = segments.find(key).orElseThrow();
        assertThat(loaded.onHand()).isEqualTo(qty("12.5"));
        assertThat(loaded.reserved()).isEqualTo(qty("2.25"));
        assertThat(loaded.available()).isEqualTo(qty("10.25"));
        assertThat(loaded.key()).isEqualTo(key);
    }

    @Test
    void savingALoadedSegmentUpdatesInPlace() {
        StockSegmentKey key = unbatched(BIN_A, StockType.UNRESTRICTED);
        segments.save(StockSegment.empty(key, EA));
        em.flush();
        em.clear();

        StockSegment loaded = segments.findForUpdate(key).orElseThrow();
        loaded.apply(new SegmentDelta(key, qty("7").amount(), EA));
        segments.save(loaded);
        em.flush();
        em.clear();

        assertThat(segments.findBySkuAndPlant(SKU, PLANT)).hasSize(1);
        assertThat(segments.find(key).orElseThrow().onHand()).isEqualTo(qty("7"));
    }

    /**
     * An unbatched segment stores its batch as the empty string, never NULL — Postgres
     * treats NULLs as distinct in a unique index, so a nullable column would silently
     * allow one stock position to exist twice.
     */
    @Test
    void theSegmentKeyIsUniqueEvenWithoutABatch() {
        StockSegmentKey key = unbatched(BIN_A, StockType.UNRESTRICTED);
        segments.save(StockSegment.empty(key, EA));
        em.flush();

        // An IDENTITY column makes Hibernate insert on persist, so the violation may
        // surface at save or at flush depending on the write batch — assert on the pair.
        assertThatThrownBy(() -> {
            segments.save(StockSegment.empty(key, EA));   // a second instance of the same key
            em.flush();
        }).isInstanceOf(Exception.class);
    }

    @Test
    void stockTypeAndBatchSeparateSegmentsOnTheSameBin() {
        segments.save(StockSegment.empty(unbatched(BIN_A, StockType.UNRESTRICTED), EA));
        segments.save(StockSegment.empty(unbatched(BIN_A, StockType.BLOCKED), EA));
        segments.save(StockSegment.empty(StockSegmentKey.of(SKU, BIN_A, B1, StockType.UNRESTRICTED), EA));
        em.flush();
        em.clear();

        assertThat(segments.findBySkuAndPlant(SKU, PLANT)).hasSize(3);
        assertThat(segments.findByBatch(B1)).hasSize(1);
    }

    // ---- documents ------------------------------------------------------

    @Test
    void aMaterialDocumentRoundTripsWithItsLinesInOrder() {
        MaterialDocument posted = MaterialDocument.builder(numbers.next(), MovementType.ofCode(309))
                .sourceClass(SourceClass.C1)
                .decisionId("decision-7")
                .createdBy("svc-iot")
                .postedAt(NOW)
                .credit(unbatched(BIN_A, StockType.UNRESTRICTED), qty("4"))
                .debit(unbatched(BIN_B, StockType.UNRESTRICTED), qty("4"))
                .post();
        documents.save(posted);
        em.flush();
        em.clear();

        MaterialDocument loaded = documents.byNumber(posted.number()).orElseThrow();
        assertThat(loaded.movementType().code()).isEqualTo(309);
        assertThat(loaded.sourceClass()).isEqualTo(SourceClass.C1);
        assertThat(loaded.decisionId()).contains("decision-7");
        assertThat(loaded.lines()).extracting(MaterialDocumentLine::indicator)
                .containsExactly(DebitCredit.CREDIT, DebitCredit.DEBIT);
        assertThat(loaded.netEffect()).isEqualTo(posted.netEffect());
    }

    /** Rehydration re-runs every posting invariant, so a stored reversal must still validate. */
    @Test
    void aReversalRoundTripsAndStillSatisfiesItsInvariants() {
        MaterialDocument original = MaterialDocument.builder(numbers.next(), MovementType.ofCode(561))
                .sourceClass(SourceClass.MANUAL).createdBy("seed").postedAt(NOW)
                .debit(unbatched(BIN_A, StockType.UNRESTRICTED), qty("12"))
                .post();
        documents.save(original);
        MaterialDocument reversal = original.reverse(numbers.next(), "erp-admin", NOW);
        documents.save(reversal);
        em.flush();
        em.clear();

        MaterialDocument loaded = documents.byNumber(reversal.number()).orElseThrow();
        assertThat(loaded.isReversal()).isTrue();
        assertThat(loaded.reversalOf()).contains(original.number());
        assertThat(loaded.lines().get(0).indicator()).isEqualTo(DebitCredit.CREDIT);
    }

    @Test
    void documentNumbersAreUniqueAndMonotonic() {
        DocumentNumber first = numbers.next();
        DocumentNumber second = numbers.next();
        assertThat(first).isNotEqualTo(second);
        assertThat(first.value()).startsWith("49").hasSize(10);
        assertThat(second.value().compareTo(first.value())).isPositive();
    }

    // ---- batches --------------------------------------------------------

    @Test
    void aBatchRoundTripsWithItsStatusAndReason() {
        Batch batch = Batch.create(SKU, B1, LocalDate.of(2026, 7, 1), LocalDate.of(2026, 8, 10));
        batch.quarantine(new ReasonCode("COLD-CHAIN-EXCURSION"));
        batches.save(batch);
        em.flush();
        em.clear();

        Batch loaded = batches.byNumber(B1).orElseThrow();
        assertThat(loaded.status()).isEqualTo(BatchStatus.QUARANTINED);
        assertThat(loaded.restrictionReason()).contains(new ReasonCode("COLD-CHAIN-EXCURSION"));
        assertThat(loaded.expiresOn()).isEqualTo(LocalDate.of(2026, 8, 10));
        assertThat(loaded.isUsable(LocalDate.of(2026, 8, 2))).isFalse();
    }

    @Test
    void savingALoadedBatchUpdatesInPlace() {
        batches.save(Batch.create(SKU, B1, LocalDate.of(2026, 7, 1), LocalDate.of(2026, 8, 10)));
        em.flush();
        em.clear();

        Batch loaded = batches.byNumber(B1).orElseThrow();
        loaded.quarantine(new ReasonCode("EXCURSION"));
        batches.save(loaded);
        em.flush();
        em.clear();

        assertThat(batches.findBySku(SKU)).hasSize(1);
        assertThat(batches.byNumber(B1).orElseThrow().status()).isEqualTo(BatchStatus.QUARANTINED);
    }

    // ---- counts ---------------------------------------------------------

    @Test
    void aCountDocumentRoundTripsThroughItsWholeLifecycle() {
        StockSegmentKey key = unbatched(BIN_A, StockType.UNRESTRICTED);
        PhysicalInventoryDocument count = PhysicalInventoryDocument.open(numbers.next(), key, qty("12"),
                new ReasonCode("IOT-DIVERGENCE"), SourceClass.C1, "decision-7", "svc-iot", NOW);
        counts.save(count);
        em.flush();
        em.clear();

        PhysicalInventoryDocument open = counts.byNumber(count.number()).orElseThrow();
        assertThat(open.status()).isEqualTo(PhysicalInventoryStatus.OPEN);
        assertThat(open.bookQuantity()).isEqualTo(qty("12"));
        assertThat(counts.openFor(key)).hasSize(1);

        open.recordCount(qty("11"), "operator", NOW.plusSeconds(600));
        open.markPosted(new DocumentNumber("4900000009"));
        counts.save(open);
        em.flush();
        em.clear();

        PhysicalInventoryDocument posted = counts.byNumber(count.number()).orElseThrow();
        assertThat(posted.status()).isEqualTo(PhysicalInventoryStatus.POSTED);
        assertThat(posted.countedQuantity()).contains(qty("11"));
        assertThat(posted.differenceDocument()).contains(new DocumentNumber("4900000009"));
        assertThat(posted.variance().magnitude()).isEqualTo(qty("1"));
        assertThat(counts.openFor(key)).isEmpty();
    }

    @Test
    void openCountsAreFoundPerSegment() {
        StockSegmentKey a = unbatched(BIN_A, StockType.UNRESTRICTED);
        StockSegmentKey b = unbatched(BIN_B, StockType.UNRESTRICTED);
        counts.save(PhysicalInventoryDocument.open(numbers.next(), a, qty("12"),
                new ReasonCode("R"), SourceClass.C0, null, "svc-iot", NOW));
        counts.save(PhysicalInventoryDocument.open(numbers.next(), b, qty("5"),
                new ReasonCode("R"), SourceClass.C0, null, "svc-iot", NOW));
        em.flush();
        em.clear();

        assertThat(counts.openFor(a)).hasSize(1);
        assertThat(counts.openFor(a).get(0).segment()).isEqualTo(a);
    }

    // ---- cross-aggregate ------------------------------------------------

    @Test
    void aLoadedDocumentAndItsSegmentsAgreeOnTheNetEffect() {
        StockSegmentKey key = unbatched(BIN_A, StockType.UNRESTRICTED);
        MaterialDocument doc = MaterialDocument.builder(numbers.next(), MovementType.ofCode(561))
                .sourceClass(SourceClass.MANUAL).createdBy("seed").postedAt(NOW)
                .debit(key, qty("12"))
                .post();
        documents.save(doc);
        StockSegment segment = StockSegment.empty(key, EA);
        for (SegmentDelta d : doc.netEffect()) segment.apply(d);
        segments.save(segment);
        em.flush();
        em.clear();

        List<SegmentDelta> reloaded = documents.byNumber(doc.number()).orElseThrow().netEffect();
        assertThat(reloaded).hasSize(1);
        assertThat(reloaded.get(0).magnitude()).isEqualTo(segments.find(key).orElseThrow().onHand());
    }
}
