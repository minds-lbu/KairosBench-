package com.erp.inventory.infrastructure;

import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/**
 * Scheduled adapter that drives the domain's TTL-expiry policy: it periodically
 * asks the use cases to auto-release holds past their TTL, so stranded
 * reservations return to available stock (the 15-min policy the RAG corpus
 * documents). The business logic lives in the domain/application layer.
 */
@Component
public class ReservationSweeper {

    private final InventoryUseCases useCases;

    public ReservationSweeper(InventoryUseCases useCases) { this.useCases = useCases; }

    @Scheduled(fixedDelayString = "${inventory.sweeper-interval-ms}")
    public void sweep() { useCases.sweepExpired(); }
}
