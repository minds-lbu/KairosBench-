package com.erp.product.domain.model;

import org.junit.jupiter.api.Test;

import java.math.BigDecimal;

import static org.assertj.core.api.Assertions.*;

/**
 * Unit-of-measure conversion — the material master's alternative-UoM table
 * (SAP MARM). Two cases matter here: a packaging UoM (1 BOX = 12 EA) and the
 * load cell's gram-to-each conversion, which is what turns the IoT tier's
 * hardcoded {@code IOT_UNIT_MASS_G} into a domain concept.
 */
class MaterialUomTest {

    private static final UnitOfMeasure EA = new UnitOfMeasure("EA");
    private static final UnitOfMeasure BOX = new UnitOfMeasure("BOX");
    private static final UnitOfMeasure G = new UnitOfMeasure("G");

    /** base EA; 1 BOX = 12 EA; 48 G = 1 EA (a 48-gram item, per hardware.md §4). */
    private MaterialUom uom() {
        return MaterialUom.of(EA,
                new UomConversion(BOX, 1, 12),
                new UomConversion(G, 48, 1));
    }

    @Test
    void baseQuantityConvertsToItself() {
        Quantity q = Quantity.of("5", EA);
        assertThat(uom().toBase(q)).isEqualTo(q);
    }

    @Test
    void alternativeUnitConvertsToBase() {
        assertThat(uom().toBase(Quantity.of("2", BOX))).isEqualTo(Quantity.of("24", EA));
    }

    @Test
    void baseConvertsToAlternativeUnit() {
        assertThat(uom().fromBase(Quantity.of("24", EA), BOX)).isEqualTo(Quantity.of("2", BOX));
    }

    @Test
    void gramsConvertToUnitCount() {
        // the load-cell case: 812.4 g of 48 g items
        assertThat(uom().toBase(Quantity.of("812.4", G))).isEqualTo(Quantity.of("16.925", EA));
    }

    @Test
    void unitCountConvertsToGrams() {
        assertThat(uom().fromBase(Quantity.of("12", EA), G)).isEqualTo(Quantity.of("576", G));
    }

    @Test
    void conversionRoundTripsForExactMultiples() {
        Quantity base = Quantity.of("36", EA);
        assertThat(uom().toBase(uom().fromBase(base, BOX))).isEqualTo(base);
    }

    @Test
    void rejectsConversionForAnUndeclaredUnit() {
        assertThatThrownBy(() -> uom().toBase(Quantity.of("1", new UnitOfMeasure("KG"))))
                .isInstanceOf(UnknownUnitOfMeasure.class)
                .hasMessageContaining("KG");
    }

    @Test
    void fromBaseRejectsAQuantityNotInTheBaseUnit() {
        assertThatThrownBy(() -> uom().fromBase(Quantity.of("1", BOX), G))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void rejectsADuplicateConversionForTheSameUnit() {
        assertThatThrownBy(() -> MaterialUom.of(EA,
                new UomConversion(BOX, 1, 12),
                new UomConversion(BOX, 1, 6)))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void rejectsAConversionRedefiningTheBaseUnit() {
        assertThatThrownBy(() -> MaterialUom.of(EA, new UomConversion(EA, 1, 2)))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void rejectsNonPositiveConversionFactors() {
        assertThatThrownBy(() -> new UomConversion(BOX, 0, 12)).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new UomConversion(BOX, 1, 0)).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void unitOfMeasureIsNormalisedAndValidated() {
        assertThat(new UnitOfMeasure("ea")).isEqualTo(EA);
        assertThatThrownBy(() -> new UnitOfMeasure(" ")).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void quantityIsThreeDecimalPlacesAndNonNegative() {
        assertThat(Quantity.of("1.0005", EA).amount()).isEqualByComparingTo(new BigDecimal("1.001"));
        assertThatThrownBy(() -> Quantity.of("-1", EA)).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void quantityArithmeticRequiresMatchingUnits() {
        assertThat(Quantity.of("2", EA).plus(Quantity.of("3", EA))).isEqualTo(Quantity.of("5", EA));
        assertThatThrownBy(() -> Quantity.of("2", EA).plus(Quantity.of("3", BOX)))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
