package com.erp.product.domain.model;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;

/**
 * A material's unit-of-measure policy: one base unit plus the alternative units
 * it can be counted, packed or weighed in.
 *
 * <p>Every stock figure in the system is held in the <b>base</b> unit; alternatives
 * exist so a document line can be posted in the unit the business actually used.
 * The gram conversion is what lets a load-cell reading become a unit count —
 * making {@code IOT_UNIT_MASS_G} a property of the material master rather than an
 * environment variable of the IoT tier.
 */
public final class MaterialUom {

    private final UnitOfMeasure base;
    private final Map<UnitOfMeasure, UomConversion> conversions;

    private MaterialUom(UnitOfMeasure base, List<UomConversion> declared) {
        if (base == null) throw new IllegalArgumentException("base unit required");
        Map<UnitOfMeasure, UomConversion> byUnit = new LinkedHashMap<>();
        for (UomConversion c : declared) {
            if (c.alternative().equals(base))
                throw new IllegalArgumentException("conversion must not redefine the base unit: " + base);
            if (byUnit.putIfAbsent(c.alternative(), c) != null)
                throw new IllegalArgumentException("duplicate conversion for unit " + c.alternative());
        }
        this.base = base;
        this.conversions = Map.copyOf(byUnit);
    }

    public static MaterialUom of(UnitOfMeasure base, UomConversion... conversions) {
        return new MaterialUom(base, List.of(conversions));
    }

    public UnitOfMeasure base() { return base; }

    /** Express {@code quantity} in the base unit. */
    public Quantity toBase(Quantity quantity) {
        if (quantity.uom().equals(base)) return quantity;
        return new Quantity(conversionFor(quantity.uom()).toBase(quantity.amount()), base);
    }

    /** Express a base-unit {@code quantity} in {@code target}. */
    public Quantity fromBase(Quantity quantity, UnitOfMeasure target) {
        if (!quantity.uom().equals(base))
            throw new IllegalArgumentException("quantity must be in the base unit " + base + ", got " + quantity.uom());
        if (target.equals(base)) return quantity;
        return new Quantity(conversionFor(target).fromBase(quantity.amount()), target);
    }

    public boolean supports(UnitOfMeasure uom) {
        return base.equals(uom) || conversions.containsKey(uom);
    }

    private UomConversion conversionFor(UnitOfMeasure uom) {
        UomConversion c = conversions.get(uom);
        if (c == null) throw new UnknownUnitOfMeasure(uom);
        return c;
    }

    @Override public boolean equals(Object o) {
        return o instanceof MaterialUom m && base.equals(m.base) && conversions.equals(m.conversions);
    }

    @Override public int hashCode() { return Objects.hash(base, conversions); }

    @Override public String toString() { return "MaterialUom[base=" + base + ", alt=" + conversions.keySet() + "]"; }
}
