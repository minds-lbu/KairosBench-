package com.erp.inventory.domain.model;

import java.math.BigDecimal;
import java.math.MathContext;
import java.math.RoundingMode;

/**
 * Reorder-point planning for one material in one plant — the min/max coverage rule
 * every ERP suite implements (SAP MRP type VB, NetSuite reorder point, D365 item
 * coverage).
 *
 * <p>This is also the <b>D0 baseline</b> the recommendation service will be measured
 * against: a closed-form rule over demand and lead time, with no access to policy
 * documents or live sensor context. What D1 can add on top of it is the experiment.
 */
public record ReorderPolicy(Sku sku, Plant plant, Quantity reorderPoint, Quantity safetyStock, int leadTimeDays) {

    public ReorderPolicy {
        if (sku == null) throw new IllegalArgumentException("sku required");
        if (plant == null) throw new IllegalArgumentException("plant required");
        if (reorderPoint == null) throw new IllegalArgumentException("reorder point required");
        if (safetyStock == null) throw new IllegalArgumentException("safety stock required");
        if (!reorderPoint.uom().equals(safetyStock.uom()))
            throw new IllegalArgumentException("reorder point and safety stock must share a unit of measure");
        if (leadTimeDays < 0) throw new IllegalArgumentException("lead time must be >= 0: " + leadTimeDays);
    }

    /**
     * The textbook formulation: {@code ROP = mu * L + z * sigma * sqrt(L)}.
     *
     * @param demandPerDay      mean daily demand (mu)
     * @param demandStdDev      standard deviation of daily demand (sigma)
     * @param serviceFactor     the service-level z-score (1.65 ≈ 95 %)
     */
    public static ReorderPolicy fromDemand(Sku sku, Plant plant, UnitOfMeasure uom,
                                           BigDecimal demandPerDay, BigDecimal demandStdDev,
                                           BigDecimal serviceFactor, int leadTimeDays) {
        BigDecimal lead = BigDecimal.valueOf(leadTimeDays);
        BigDecimal safety = serviceFactor.multiply(demandStdDev).multiply(lead.sqrt(MathContext.DECIMAL64));
        BigDecimal cycle = demandPerDay.multiply(lead);
        Quantity safetyStock = new Quantity(safety.setScale(Quantity.SCALE, RoundingMode.HALF_UP), uom);
        Quantity reorderPoint = new Quantity(cycle.setScale(Quantity.SCALE, RoundingMode.HALF_UP), uom)
                .plus(safetyStock);
        return new ReorderPolicy(sku, plant, reorderPoint, safetyStock, leadTimeDays);
    }

    /** True once coverage has fallen to the reorder point — at it, not below it. */
    public boolean needsReorder(Quantity available, Quantity onOrder) {
        return !reorderPoint.isLessThan(available.plus(onOrder));
    }

    /** How much to order to reach the reorder point plus a full safety buffer. */
    public Quantity shortfall(Quantity available, Quantity onOrder) {
        Quantity target = reorderPoint.plus(safetyStock);
        Quantity covered = available.plus(onOrder);
        return covered.isLessThan(target) ? target.minus(covered) : Quantity.zero(reorderPoint.uom());
    }
}
