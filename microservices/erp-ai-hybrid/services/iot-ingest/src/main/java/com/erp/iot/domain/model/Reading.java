package com.erp.iot.domain.model;

/** One sensor value inside an envelope. {@code samples} is the median-of-N the device applied. */
public record Reading(String stream, double value, String unit, Quality quality, int samples) {

    public Reading {
        if (stream == null || stream.isBlank()) {
            throw new IllegalArgumentException("reading stream must not be blank");
        }
        quality = quality == null ? Quality.OK : quality;
    }

    public static Reading of(String stream, double value, String unit) {
        return new Reading(stream, value, unit, Quality.OK, 1);
    }
}
