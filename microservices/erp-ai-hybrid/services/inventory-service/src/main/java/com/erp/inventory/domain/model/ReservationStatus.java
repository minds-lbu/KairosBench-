package com.erp.inventory.domain.model;

/** Reservation lifecycle. Terminal transitions are only legal from HELD. */
public enum ReservationStatus { HELD, RELEASED, COMMITTED, EXPIRED }
