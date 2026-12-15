package com.erp.inventory.domain.model;

import java.util.List;

/**
 * A material's stock position in one plant, aggregated across every bin, batch and
 * condition — the available-to-promise view.
 *
 * <p>{@code onHand} and {@code available} are different numbers and stay that way:
 * quarantining a batch moves units from available to unavailable without any of them
 * leaving the building. Callers that only look at on-hand will happily promise stock
 * that is sitting in quality inspection.
 */
public record StockPosition(Sku sku, Plant plant, Quantity onHand, Quantity reserved,
                            Quantity available, Quantity unavailable) {

    /**
     * Aggregate {@code segments} for one material in one plant. {@code uom} is the
     * material's base unit and fixes the answer's unit even when there are no segments.
     */
    public static StockPosition of(Sku sku, Plant plant, List<StockSegment> segments, UnitOfMeasure uom) {
        if (sku == null) throw new IllegalArgumentException("sku required");
        if (plant == null) throw new IllegalArgumentException("plant required");
        if (uom == null) throw new IllegalArgumentException("unit of measure required");

        Quantity onHand = Quantity.zero(uom);
        Quantity reserved = Quantity.zero(uom);
        Quantity available = Quantity.zero(uom);
        Quantity unavailable = Quantity.zero(uom);

        for (StockSegment s : segments) {
            if (!sku.equals(s.key().sku()))
                throw new IllegalArgumentException("segment " + s.key() + " is not for material " + sku);
            if (!plant.equals(s.key().plant()))
                throw new IllegalArgumentException("segment " + s.key() + " is not in plant " + plant);

            onHand = onHand.plus(s.onHand());
            reserved = reserved.plus(s.reserved());
            if (s.countsTowardsAvailability()) available = available.plus(s.available());
            else unavailable = unavailable.plus(s.onHand());
        }
        return new StockPosition(sku, plant, onHand, reserved, available, unavailable);
    }

    @Override public String toString() {
        return sku + "@" + plant + " on-hand=" + onHand + " available=" + available;
    }
}
