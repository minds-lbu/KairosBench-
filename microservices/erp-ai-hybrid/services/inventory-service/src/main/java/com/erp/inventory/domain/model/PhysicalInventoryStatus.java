package com.erp.inventory.domain.model;

/** OPEN → COUNTED → POSTED. A posted count is closed; corrections are new counts. */
public enum PhysicalInventoryStatus { OPEN, COUNTED, POSTED }
