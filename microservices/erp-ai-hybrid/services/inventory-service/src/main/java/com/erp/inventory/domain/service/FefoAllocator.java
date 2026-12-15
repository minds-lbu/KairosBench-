package com.erp.inventory.domain.service;

import com.erp.inventory.domain.model.Batch;
import com.erp.inventory.domain.model.BatchAllocation;
import com.erp.inventory.domain.model.BatchStock;
import com.erp.inventory.domain.model.InsufficientStock;
import com.erp.inventory.domain.model.Quantity;
import com.erp.inventory.domain.model.UnitOfMeasure;

import java.time.LocalDate;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;

/**
 * Domain service: first-expiry-first-out allocation across batches.
 *
 * <p>Only <b>usable</b> batches are candidates — in date and unrestricted — so a
 * cold-chain quarantine takes stock out of picking without any caller having to
 * remember to filter. Unusable stock also does not count towards the requirement,
 * which is why a warehouse full of quarantined product still reports a shortfall.
 *
 * <p>Ordering is {@link Batch#BY_EXPIRY_THEN_NUMBER}: expiry first, batch number to
 * break ties. The tie-break exists for reproducibility — an arbitrary order would
 * make two runs of the same benchmark draw from different batches.
 */
public class FefoAllocator {

    public List<BatchAllocation> allocate(Quantity required, List<BatchStock> stock, LocalDate today) {
        if (required == null || !required.isPositive())
            throw new IllegalArgumentException("required quantity must be > 0");
        if (stock == null) throw new IllegalArgumentException("stock required");
        if (today == null) throw new IllegalArgumentException("date required");

        UnitOfMeasure uom = required.uom();
        List<BatchStock> candidates = stock.stream()
                .peek(s -> requireSameUnit(uom, s))
                .filter(s -> s.batch().isUsable(today))
                .filter(s -> s.available().isPositive())
                .sorted(Comparator.comparing(BatchStock::batch, Batch.BY_EXPIRY_THEN_NUMBER))
                .toList();

        List<BatchAllocation> allocations = new ArrayList<>();
        Quantity outstanding = required;
        for (BatchStock candidate : candidates) {
            if (outstanding.isZero()) break;
            Quantity drawn = candidate.available().isLessThan(outstanding) ? candidate.available() : outstanding;
            allocations.add(new BatchAllocation(candidate.batch().number(), drawn));
            outstanding = outstanding.minus(drawn);
        }
        if (!outstanding.isZero())
            throw new InsufficientStock(required.minus(outstanding), required);
        return List.copyOf(allocations);
    }

    private static void requireSameUnit(UnitOfMeasure expected, BatchStock stock) {
        if (!expected.equals(stock.available().uom()))
            throw new IllegalArgumentException("batch " + stock.batch().number() + " is held in "
                    + stock.available().uom() + ", not " + expected);
    }
}
