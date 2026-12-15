package com.erp.inventory.domain.model;

import org.junit.jupiter.api.Test;

import java.time.LocalDate;

import static org.assertj.core.api.Assertions.*;

/**
 * The Batch aggregate — a quality judgement about a whole lot.
 *
 * <p>Deliberately distinct from {@link StockType}, which is a property of a stock
 * segment. The batch <b>decides</b> (expired, excursion, recall); the segments are
 * where that decision materialises, via a posted movement. Keeping the two apart is
 * what stops "is this stock usable?" having two disagreeing answers.
 */
class BatchTest {

    private static final Sku SKU = new Sku("SKU-900");
    private static final LocalDate MADE = LocalDate.of(2026, 7, 1);
    private static final LocalDate EXPIRES = LocalDate.of(2026, 8, 10);

    private Batch batch() {
        return Batch.create(SKU, new BatchNumber("B-1"), MADE, EXPIRES);
    }

    // ---- expiry ---------------------------------------------------------

    @Test
    void aNewBatchIsUnrestrictedAndUsable() {
        Batch b = batch();
        assertThat(b.status()).isEqualTo(BatchStatus.UNRESTRICTED);
        assertThat(b.isUsable(LocalDate.of(2026, 8, 2))).isTrue();
        assertThat(b.restrictionReason()).isEmpty();
    }

    @Test
    void aBatchIsStillUsableOnItsExpiryDate() {
        assertThat(batch().isExpired(EXPIRES)).isFalse();
        assertThat(batch().isUsable(EXPIRES)).isTrue();
    }

    @Test
    void aBatchIsExpiredTheDayAfterItsExpiryDate() {
        Batch b = batch();
        assertThat(b.isExpired(EXPIRES.plusDays(1))).isTrue();
        assertThat(b.isUsable(EXPIRES.plusDays(1))).isFalse();      // unrestricted, but past date
        assertThat(b.status()).isEqualTo(BatchStatus.UNRESTRICTED); // status is a separate judgement
    }

    @Test
    void expiryMustFollowManufacture() {
        assertThatThrownBy(() -> Batch.create(SKU, new BatchNumber("B-1"), EXPIRES, MADE))
                .isInstanceOf(IllegalArgumentException.class);
    }

    // ---- state machine --------------------------------------------------

    @Test
    void quarantineTakesAnUnrestrictedBatchOutOfUseAndRecordsWhy() {
        Batch b = batch();
        b.quarantine(new ReasonCode("COLD-CHAIN-EXCURSION"));
        assertThat(b.status()).isEqualTo(BatchStatus.QUARANTINED);
        assertThat(b.isUsable(LocalDate.of(2026, 8, 2))).isFalse();
        assertThat(b.restrictionReason()).contains(new ReasonCode("COLD-CHAIN-EXCURSION"));
    }

    @Test
    void releaseReturnsAQuarantinedBatchToUseAndClearsTheReason() {
        Batch b = batch();
        b.quarantine(new ReasonCode("COLD-CHAIN-EXCURSION"));
        b.release();
        assertThat(b.status()).isEqualTo(BatchStatus.UNRESTRICTED);
        assertThat(b.restrictionReason()).isEmpty();
        assertThat(b.isUsable(LocalDate.of(2026, 8, 2))).isTrue();
    }

    @Test
    void releasingABatchThatIsNotQuarantinedIsRejected() {
        assertThatThrownBy(() -> batch().release()).isInstanceOf(IllegalBatchState.class);
    }

    @Test
    void aBatchCanBeBlockedFromUnrestrictedOrFromQuarantine() {
        Batch fromUnrestricted = batch();
        fromUnrestricted.block(new ReasonCode("RECALL"));
        assertThat(fromUnrestricted.status()).isEqualTo(BatchStatus.BLOCKED);

        Batch fromQuarantine = batch();
        fromQuarantine.quarantine(new ReasonCode("EXCURSION"));
        fromQuarantine.block(new ReasonCode("INSPECTION-FAILED"));
        assertThat(fromQuarantine.status()).isEqualTo(BatchStatus.BLOCKED);
        assertThat(fromQuarantine.restrictionReason()).contains(new ReasonCode("INSPECTION-FAILED"));
    }

    @Test
    void aBlockedBatchCannotBeReleased() {
        Batch b = batch();
        b.block(new ReasonCode("RECALL"));
        assertThatThrownBy(b::release).isInstanceOf(IllegalBatchState.class);
    }

    @Test
    void aBatchCanBeScrappedFromAnyLiveState() {
        Batch unrestricted = batch();
        unrestricted.scrap(new ReasonCode("EXPIRED"));
        assertThat(unrestricted.status()).isEqualTo(BatchStatus.SCRAPPED);

        Batch blocked = batch();
        blocked.block(new ReasonCode("RECALL"));
        blocked.scrap(new ReasonCode("DISPOSED"));
        assertThat(blocked.status()).isEqualTo(BatchStatus.SCRAPPED);
    }

    @Test
    void aScrappedBatchIsTerminal() {
        Batch b = batch();
        b.scrap(new ReasonCode("EXPIRED"));
        assertThatThrownBy(() -> b.scrap(new ReasonCode("AGAIN"))).isInstanceOf(IllegalBatchState.class);
        assertThatThrownBy(() -> b.quarantine(new ReasonCode("X"))).isInstanceOf(IllegalBatchState.class);
        assertThat(b.isUsable(LocalDate.of(2026, 8, 2))).isFalse();
    }

    @Test
    void quarantiningTwiceIsRejectedSoCallersCannotDoublePost() {
        Batch b = batch();
        b.quarantine(new ReasonCode("EXCURSION"));
        assertThatThrownBy(() -> b.quarantine(new ReasonCode("EXCURSION")))
                .isInstanceOf(IllegalBatchState.class);
    }

    @Test
    void aRestrictionAlwaysCarriesAReason() {
        assertThatThrownBy(() -> batch().quarantine(null)).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> batch().block(null)).isInstanceOf(IllegalArgumentException.class);
    }

    // ---- expiry ordering (FEFO input) -----------------------------------

    @Test
    void batchesOrderByExpiryThenByNumberForDeterminism() {
        Batch early = Batch.create(SKU, new BatchNumber("B-9"), MADE, EXPIRES.minusDays(1));
        Batch lateA = Batch.create(SKU, new BatchNumber("B-1"), MADE, EXPIRES);
        Batch lateB = Batch.create(SKU, new BatchNumber("B-2"), MADE, EXPIRES);

        assertThat(Batch.BY_EXPIRY_THEN_NUMBER.compare(early, lateA)).isNegative();
        assertThat(Batch.BY_EXPIRY_THEN_NUMBER.compare(lateA, lateB)).isNegative();
        assertThat(Batch.BY_EXPIRY_THEN_NUMBER.compare(lateA, lateA)).isZero();
    }
}
