package com.erp.product.domain.model;

/** Raised when a conversion is requested for a unit the material does not declare. */
public class UnknownUnitOfMeasure extends RuntimeException {

    private final UnitOfMeasure uom;

    public UnknownUnitOfMeasure(UnitOfMeasure uom) {
        super("no conversion declared for unit of measure " + uom);
        this.uom = uom;
    }

    public UnitOfMeasure uom() { return uom; }
}
