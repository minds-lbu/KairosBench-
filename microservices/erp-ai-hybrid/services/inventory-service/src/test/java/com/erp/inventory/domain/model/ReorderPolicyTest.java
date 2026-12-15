package com.erp.inventory.domain.model;

import org.junit.jupiter.api.Test;

import java.math.BigDecimal;

import static org.assertj.core.api.Assertions.*;

/**
 * Reorder-point planning — the classic safety-stock formulation ERP suites use, and
 * the deterministic (D0) baseline the recommendation service will be compared against.
 */
class ReorderPolicyTest {

    private static final Sku SKU = new Sku("SKU-900");
    private static final UnitOfMeasure EA = new UnitOfMeasure("EA");
    private static final Plant PLANT = new Plant("1000");

    private static Quantity qty(String amount) { return Quantity.of(amount, EA); }

    private ReorderPolicy policy() {
        return new ReorderPolicy(SKU, PLANT, qty("20"), qty("5"), 7);
    }

    @Test
    void stockAboveTheReorderPointNeedsNothing() {
        assertThat(policy().needsReorder(qty("25"), Quantity.zero(EA))).isFalse();
    }

    @Test
    void stockAtTheReorderPointTriggersAReorder() {
        // at the point, not below it — ordering late by one unit is the classic off-by-one
        assertThat(policy().needsReorder(qty("20"), Quantity.zero(EA))).isTrue();
    }

    @Test
    void stockAlreadyOnOrderCountsTowardsCoverage() {
        assertThat(policy().needsReorder(qty("10"), qty("15"))).isFalse();
        assertThat(policy().needsReorder(qty("10"), qty("5"))).isTrue();
    }

    @Test
    void theShortfallRefillsToTheReorderPointPlusSafetyStock() {
        // target = reorder point 20 + safety 5 = 25; covered = 10 + 2 = 12
        assertThat(policy().shortfall(qty("10"), qty("2"))).isEqualTo(qty("13"));
    }

    @Test
    void thereIsNoShortfallWhenCoverageIsSufficient() {
        assertThat(policy().shortfall(qty("30"), Quantity.zero(EA))).isEqualTo(Quantity.zero(EA));
    }

    // ---- the classic formula --------------------------------------------

    @Test
    void theReorderPointIsDemandOverLeadTimePlusSafetyStock() {
        // ROP = mu * L + z * sigma * sqrt(L); 3/day over 7 days, sigma 1, z 1.65
        ReorderPolicy derived = ReorderPolicy.fromDemand(SKU, PLANT, EA,
                new BigDecimal("3"), new BigDecimal("1"), new BigDecimal("1.65"), 7);

        // cycle stock 3*7 = 21; safety 1.65 * 1 * sqrt(7) = 4.3655 -> 4.365; ROP 25.365
        assertThat(derived.safetyStock()).isEqualTo(qty("4.365"));
        assertThat(derived.reorderPoint()).isEqualTo(qty("25.365"));
        assertThat(derived.leadTimeDays()).isEqualTo(7);
    }

    @Test
    void zeroDemandVarianceLeavesNoSafetyStock() {
        ReorderPolicy derived = ReorderPolicy.fromDemand(SKU, PLANT, EA,
                new BigDecimal("2"), BigDecimal.ZERO, new BigDecimal("1.65"), 5);

        assertThat(derived.safetyStock()).isEqualTo(Quantity.zero(EA));
        assertThat(derived.reorderPoint()).isEqualTo(qty("10"));
    }

    // ---- validation -----------------------------------------------------

    @Test
    void aLeadTimeCannotBeNegative() {
        assertThatThrownBy(() -> new ReorderPolicy(SKU, PLANT, qty("20"), qty("5"), -1))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void theReorderPointAndSafetyStockMustShareAUnit() {
        assertThatThrownBy(() -> new ReorderPolicy(SKU, PLANT, qty("20"),
                Quantity.of("5", new UnitOfMeasure("BOX")), 7))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
