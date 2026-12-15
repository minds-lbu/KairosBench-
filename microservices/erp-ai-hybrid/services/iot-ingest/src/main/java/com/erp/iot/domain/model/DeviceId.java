package com.erp.iot.domain.model;

/** Device identity as a typed value — verified at the broker, carried as data. */
public record DeviceId(String value) {

    public DeviceId {
        if (value == null || value.isBlank()) {
            throw new IllegalArgumentException("deviceId must not be blank");
        }
        value = value.trim();
    }

    public static DeviceId of(String value) { return new DeviceId(value); }

    @Override public String toString() { return value; }
}
