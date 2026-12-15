package com.erp.inventory.application;

/** What a cold-chain assessment did about a batch. */
public enum ColdChainAction {

    /** Within budget and in date — nothing posted. */
    NONE,
    /** Exposure budget breached: batch quarantined, stock moved to quality inspection (322). */
    QUARANTINED,
    /** Past its expiry date: batch and its stock written off (551). */
    SCRAPPED,
    /** Inspection passed: batch and its stock returned to unrestricted (321). */
    RELEASED
}
