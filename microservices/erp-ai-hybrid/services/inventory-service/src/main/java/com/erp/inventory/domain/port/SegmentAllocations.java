package com.erp.inventory.domain.port;

import com.erp.inventory.domain.model.SegmentHold;

import java.util.List;

/**
 * Outbound port recording which segments a reservation drew from.
 *
 * <p>Without this, a release or a shipment would have to re-run FEFO and could return
 * units to a different bin or batch than the one they were held in — quietly corrupting
 * the position it was meant to restore.
 */
public interface SegmentAllocations {
    void save(long reservationId, List<SegmentHold> holds);
    List<SegmentHold> forReservation(long reservationId);
    void delete(long reservationId);
}
