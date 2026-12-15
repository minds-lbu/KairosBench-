package com.alexbank.aml.monitoring.application.port;

import com.alexbank.aml.monitoring.domain.model.AlertId;
import com.alexbank.aml.monitoring.domain.model.AlertObligation;

import java.time.Instant;
import java.util.List;
import java.util.Optional;

/**
 * Persistence port for the regulatory obligation ledger.
 *
 * See {@link AlertObligation} for why the ledger exists at all.
 */
public interface AlertObligationRepository {

    void save(AlertObligation obligation);

    Optional<AlertObligation> findByAlertId(AlertId alertId);

    /**
     * Obligations that are past their deadline, still undischarged, and whose
     * breach has not yet been counted.
     *
     * Batched so a long backlog cannot stall a single sweep. The sweeper
     * counts what it finds and picks up the rest on the next pass.
     */
    List<AlertObligation> findUncountedBreaches(Instant asOf, int limit);

    /** Currently outstanding: opened, not discharged, deadline not yet passed. */
    long countOutstanding(Instant asOf);

    /**
     * Currently overdue: opened, not discharged, deadline passed.
     *
     * This is the gauge that rises during a fault while every latency SLI stays
     * flat. It is the primary visual for the RQ2 argument.
     */
    long countOverdue(Instant asOf);
}
