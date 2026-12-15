package com.erp.inventory.application;

import com.erp.inventory.domain.model.*;
import com.erp.inventory.domain.service.ColdChainMonitor;
import com.erp.inventory.support.Fakes;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.List;

import static org.assertj.core.api.Assertions.*;

/**
 * Outside-in test of the cold-chain use case: exposure assessment driving real
 * stock postings.
 *
 * <p>This is where the batch decision and the stock projection meet. The batch
 * decides (excursion, expiry); the movement (322 quarantine / 321 release / 551
 * scrap) is how that decision reaches the quantities — nothing edits stock directly.
 */
class AssessColdChainTest {

    private static final Sku SKU = new Sku("SKU-900");
    private static final UnitOfMeasure EA = new UnitOfMeasure("EA");
    private static final StorageBin BIN =
            new StorageBin(new StorageLocation(new Plant("1000"), "0001"), "COLD-1");
    private static final BatchNumber B1 = new BatchNumber("B-1");
    private static final Instant NOW = Instant.parse("2026-08-02T10:00:00Z");
    private static final LocalDate MADE = LocalDate.of(2026, 7, 1);
    private static final LocalDate EXPIRES = LocalDate.of(2026, 8, 10);

    private Fakes.Segments segments;
    private Fakes.Documents documents;
    private Fakes.BatchStore batchStore;
    private Fakes.TemperatureLog temperatures;
    private PostGoodsMovement posting;
    private AssessColdChain coldChain;

    @BeforeEach
    void setUp() {
        segments = new Fakes.Segments();
        documents = new Fakes.Documents();
        batchStore = new Fakes.BatchStore();
        temperatures = new Fakes.TemperatureLog();
        Clock clock = Clock.fixed(NOW, ZoneOffset.UTC);
        posting = new PostGoodsMovement(documents, segments, new Fakes.Numbers(), clock);
        // limit 8 °C, budget 60 degree-minutes, rolling 1-hour window
        ColdChainMonitor monitor = new ColdChainMonitor(
                new ColdChainPolicy(Celsius.of("8"), DegreeMinutes.of("60"), Duration.ofHours(1)));
        coldChain = new AssessColdChain(batchStore, temperatures, segments, posting,
                monitor, SourceClass.C0, clock);
    }

    private static StockSegmentKey seg(StockType type) {
        return StockSegmentKey.of(SKU, BIN, B1, type);
    }

    private static Quantity qty(String amount) { return Quantity.of(amount, EA); }

    private Quantity onHand(StockType type) {
        return segments.find(seg(type)).map(StockSegment::onHand).orElse(Quantity.zero(EA));
    }

    private void seedStock(String units) {
        posting.post(new GoodsMovement(MovementType.ofCode(561), SourceClass.MANUAL, null, "seed", null,
                List.of(new MaterialDocumentLine(seg(StockType.UNRESTRICTED), qty(units), DebitCredit.DEBIT))));
    }

    private Batch seedBatch(LocalDate expiresOn) {
        return batchStore.save(Batch.create(SKU, B1, MADE, expiresOn));
    }

    private void readings(String celsius, int minutesAgo) {
        temperatures.record(B1, new TemperatureReading(NOW.minusSeconds(minutesAgo * 60L), Celsius.of(celsius)));
        temperatures.record(B1, new TemperatureReading(NOW, Celsius.of(celsius)));
    }

    private MaterialDocument lastDocument() {
        return documents.all().get(documents.all().size() - 1);
    }

    // ---- within budget --------------------------------------------------

    @Test
    void aBatchWithinBudgetIsLeftAlone() {
        seedBatch(EXPIRES);
        seedStock("12");
        readings("4", 40);

        ColdChainOutcome outcome = coldChain.assess(B1, "svc-iot");

        assertThat(outcome.action()).isEqualTo(ColdChainAction.NONE);
        assertThat(outcome.document()).isEmpty();
        assertThat(batchStore.byNumber(B1).orElseThrow().status()).isEqualTo(BatchStatus.UNRESTRICTED);
        assertThat(onHand(StockType.UNRESTRICTED)).isEqualTo(qty("12"));
        assertThat(documents.all()).hasSize(1);          // the seed posting only
    }

    @Test
    void theOutcomeCarriesTheExposureItWasBasedOn() {
        seedBatch(EXPIRES);
        seedStock("12");
        readings("10", 30);      // 2 °C over for 30 min = 60 degree-minutes, exactly the budget

        ColdChainOutcome outcome = coldChain.assess(B1, "svc-iot");

        assertThat(outcome.assessment()).isPresent();
        assertThat(outcome.assessment().orElseThrow().accumulated()).isEqualTo(DegreeMinutes.of("60"));
        assertThat(outcome.action()).isEqualTo(ColdChainAction.NONE);   // at budget is still within it
    }

    // ---- breach ---------------------------------------------------------

    @Test
    void aBreachedBudgetQuarantinesTheBatchAndMovesStockToQualityInspection() {
        seedBatch(EXPIRES);
        seedStock("12");
        readings("12", 40);      // 4 °C over for 40 min = 160 degree-minutes

        ColdChainOutcome outcome = coldChain.assess(B1, "svc-iot");

        assertThat(outcome.action()).isEqualTo(ColdChainAction.QUARANTINED);
        assertThat(batchStore.byNumber(B1).orElseThrow().status()).isEqualTo(BatchStatus.QUARANTINED);
        assertThat(onHand(StockType.UNRESTRICTED)).isEqualTo(qty("0"));
        assertThat(onHand(StockType.QUALITY_INSPECTION)).isEqualTo(qty("12"));
        assertThat(lastDocument().movementType().code()).isEqualTo(322);
    }

    @Test
    void quarantinedStockIsStillOnHandButNoLongerAvailable() {
        seedBatch(EXPIRES);
        seedStock("12");
        readings("12", 40);
        coldChain.assess(B1, "svc-iot");

        StockSegment quarantined = segments.find(seg(StockType.QUALITY_INSPECTION)).orElseThrow();
        assertThat(quarantined.onHand()).isEqualTo(qty("12"));       // not deleted
        assertThat(quarantined.countsTowardsAvailability()).isFalse();
    }

    @Test
    void thePostingRecordsTheRequestClassAndTheReason() {
        seedBatch(EXPIRES);
        seedStock("12");
        readings("12", 40);

        coldChain.assess(B1, "svc-iot");

        assertThat(lastDocument().sourceClass()).isEqualTo(SourceClass.C0);
        assertThat(lastDocument().reason()).contains(new ReasonCode("COLD-CHAIN-EXCURSION"));
        assertThat(lastDocument().createdBy()).isEqualTo("svc-iot");
    }

    @Test
    void anAlreadyQuarantinedBatchIsNotQuarantinedTwice() {
        seedBatch(EXPIRES);
        seedStock("12");
        readings("12", 40);
        coldChain.assess(B1, "svc-iot");
        int afterFirst = documents.all().size();

        ColdChainOutcome second = coldChain.assess(B1, "svc-iot");

        assertThat(second.action()).isEqualTo(ColdChainAction.NONE);
        assertThat(documents.all()).hasSize(afterFirst);
    }

    @Test
    void aBatchWithNoStockLeftIsStillQuarantinedWithoutAPosting() {
        seedBatch(EXPIRES);
        readings("12", 40);

        ColdChainOutcome outcome = coldChain.assess(B1, "svc-iot");

        assertThat(outcome.action()).isEqualTo(ColdChainAction.QUARANTINED);
        assertThat(outcome.document()).isEmpty();
        assertThat(batchStore.byNumber(B1).orElseThrow().status()).isEqualTo(BatchStatus.QUARANTINED);
    }

    // ---- expiry ---------------------------------------------------------

    @Test
    void anExpiredBatchIsScrappedRegardlessOfTemperature() {
        seedBatch(LocalDate.of(2026, 8, 1));     // yesterday
        seedStock("12");
        readings("4", 40);                       // perfectly cold

        ColdChainOutcome outcome = coldChain.assess(B1, "svc-iot");

        assertThat(outcome.action()).isEqualTo(ColdChainAction.SCRAPPED);
        assertThat(batchStore.byNumber(B1).orElseThrow().status()).isEqualTo(BatchStatus.SCRAPPED);
        assertThat(onHand(StockType.UNRESTRICTED)).isEqualTo(qty("0"));
        assertThat(lastDocument().movementType().code()).isEqualTo(551);
        assertThat(lastDocument().reason()).contains(new ReasonCode("EXPIRED"));
    }

    // ---- release --------------------------------------------------------

    @Test
    void releasingAQuarantinedBatchReturnsStockToUnrestricted() {
        seedBatch(EXPIRES);
        seedStock("12");
        readings("12", 40);
        coldChain.assess(B1, "svc-iot");

        ColdChainOutcome outcome = coldChain.release(B1, "quality-officer");

        assertThat(outcome.action()).isEqualTo(ColdChainAction.RELEASED);
        assertThat(batchStore.byNumber(B1).orElseThrow().status()).isEqualTo(BatchStatus.UNRESTRICTED);
        assertThat(onHand(StockType.UNRESTRICTED)).isEqualTo(qty("12"));
        assertThat(onHand(StockType.QUALITY_INSPECTION)).isEqualTo(qty("0"));
        assertThat(lastDocument().movementType().code()).isEqualTo(321);
    }

    @Test
    void releasingABatchThatIsNotQuarantinedIsRejected() {
        seedBatch(EXPIRES);
        seedStock("12");

        assertThatThrownBy(() -> coldChain.release(B1, "quality-officer"))
                .isInstanceOf(IllegalBatchState.class);
    }

    // ---- lookup ---------------------------------------------------------

    @Test
    void anUnknownBatchIsRejected() {
        assertThatThrownBy(() -> coldChain.assess(new BatchNumber("NOPE"), "svc-iot"))
                .isInstanceOf(BatchNotFound.class);
        assertThatThrownBy(() -> coldChain.release(new BatchNumber("NOPE"), "svc-iot"))
                .isInstanceOf(BatchNotFound.class);
    }
}
