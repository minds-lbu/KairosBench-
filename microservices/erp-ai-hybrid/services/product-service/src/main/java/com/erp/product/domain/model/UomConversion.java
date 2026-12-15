package com.erp.product.domain.model;

import java.math.BigDecimal;
import java.math.RoundingMode;

/**
 * One row of the alternative-unit table (SAP MARM): {@code numerator × alternative
 * = denominator × base}.
 *
 * <pre>
 *   1 BOX = 12 EA   →  new UomConversion(BOX, 1, 12)
 *   48 G  = 1 EA    →  new UomConversion(G,  48, 1)     // a 48-gram item
 * </pre>
 */
public record UomConversion(UnitOfMeasure alternative, int numerator, int denominator) {

    public UomConversion {
        if (alternative == null) throw new IllegalArgumentException("alternative unit required");
        if (numerator <= 0) throw new IllegalArgumentException("numerator must be > 0: " + numerator);
        if (denominator <= 0) throw new IllegalArgumentException("denominator must be > 0: " + denominator);
    }

    /** Convert an amount expressed in the alternative unit into the base unit. */
    public BigDecimal toBase(BigDecimal alternativeAmount) {
        return alternativeAmount.multiply(BigDecimal.valueOf(denominator))
                .divide(BigDecimal.valueOf(numerator), Quantity.SCALE, RoundingMode.HALF_UP);
    }

    /** Convert an amount expressed in the base unit into the alternative unit. */
    public BigDecimal fromBase(BigDecimal baseAmount) {
        return baseAmount.multiply(BigDecimal.valueOf(numerator))
                .divide(BigDecimal.valueOf(denominator), Quantity.SCALE, RoundingMode.HALF_UP);
    }
}
