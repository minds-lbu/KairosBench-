package com.erp.inventory.domain.model;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;

import static org.assertj.core.api.Assertions.*;

/**
 * The movement-type catalogue. Codes follow the ERP convention the whole design
 * inherits: stock is never mutated directly, it is moved by a coded, auditable
 * movement — so the code itself carries the semantics of what happened.
 */
class MovementTypeTest {

    @ParameterizedTest
    @CsvSource({
            "561, RECEIPT",     // initial stock entry
            "101, RECEIPT",     // goods receipt
            "201, ISSUE",       // goods issue to consumption
            "309, TRANSFER",    // reclassification / bin transfer
            "321, TRANSFER",    // quality inspection -> unrestricted
            "322, TRANSFER",    // unrestricted -> quality inspection
            "350, TRANSFER",    // unrestricted -> blocked
            "551, ISSUE",       // scrapping
            "701, RECEIPT",     // physical-inventory surplus
            "702, ISSUE",       // physical-inventory loss
    })
    void codesResolveToTheirDirection(int code, MovementDirection direction) {
        assertThat(MovementType.ofCode(code).direction()).isEqualTo(direction);
    }

    @Test
    void anUnknownCodeIsRejected() {
        assertThatThrownBy(() -> MovementType.ofCode(999))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("999");
    }

    @ParameterizedTest
    @ValueSource(ints = {701, 702, 350, 322, 551})
    void deviationsRequireAReasonCode(int code) {
        assertThat(MovementType.ofCode(code).requiresReason()).isTrue();
    }

    @ParameterizedTest
    @ValueSource(ints = {561, 101, 201, 309, 321})
    void routineMovementsDoNotRequireAReasonCode(int code) {
        assertThat(MovementType.ofCode(code).requiresReason()).isFalse();
    }

    @Test
    void reversingADirectionInvertsIt() {
        assertThat(MovementDirection.RECEIPT.inverse()).isEqualTo(MovementDirection.ISSUE);
        assertThat(MovementDirection.ISSUE.inverse()).isEqualTo(MovementDirection.RECEIPT);
        assertThat(MovementDirection.TRANSFER.inverse()).isEqualTo(MovementDirection.TRANSFER);
    }

    @Test
    void stockTypeTransfersDeclareTheirSourceAndTarget() {
        MovementType release = MovementType.ofCode(321);
        assertThat(release.creditFrom()).contains(StockType.QUALITY_INSPECTION);
        assertThat(release.debitTo()).contains(StockType.UNRESTRICTED);

        MovementType block = MovementType.ofCode(350);
        assertThat(block.creditFrom()).contains(StockType.UNRESTRICTED);
        assertThat(block.debitTo()).contains(StockType.BLOCKED);
    }

    /** 322 is the cold-chain quarantine; without it nothing ever produces QI stock for 321 to release. */
    @Test
    void quarantineAndReleaseAreEachOthersInverse() {
        MovementType quarantine = MovementType.ofCode(322);
        MovementType release = MovementType.ofCode(321);
        assertThat(quarantine.creditFrom()).isEqualTo(release.debitTo());
        assertThat(quarantine.debitTo()).isEqualTo(release.creditFrom());
    }

    @Test
    void scrappingIssuesStockFromAnyCondition() {
        MovementType scrap = MovementType.ofCode(551);
        assertThat(scrap.direction()).isEqualTo(MovementDirection.ISSUE);
        assertThat(scrap.creditFrom()).isEmpty();       // expired stock may be scrapped from QI or blocked
    }

    @Test
    void aFreeTransferConstrainsNoStockType() {
        MovementType reclassify = MovementType.ofCode(309);
        assertThat(reclassify.creditFrom()).isEmpty();
        assertThat(reclassify.debitTo()).isEmpty();
    }
}
