package com.erp.iot.domain.model;

/**
 * Load-cell calibration: the constants recorded by the protocol in
 * docs/iot/hardware.md §4. Inverting them turns grams into a unit count.
 *
 * The result is deliberately fractional. The fractional part IS the signal the
 * tolerance decision reasons about — rounding here would delete the phenomenon
 * under study.
 */
public record Calibration(double unitMassGrams, double tareGrams) {

    public Calibration {
        if (unitMassGrams <= 0) {
            throw new IllegalArgumentException("unitMassGrams must be positive");
        }
    }

    public double unitsFrom(double grams) { return (grams - tareGrams) / unitMassGrams; }
}
