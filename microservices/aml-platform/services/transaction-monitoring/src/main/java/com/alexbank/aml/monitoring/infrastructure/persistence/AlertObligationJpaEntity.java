package com.alexbank.aml.monitoring.infrastructure.persistence;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

import java.time.Instant;
import java.util.UUID;

@Entity
@Table(name = "alert_obligations")
class AlertObligationJpaEntity {

    @Id
    @Column(name = "alert_id", nullable = false)
    private UUID alertId;

    @Column(name = "transaction_id", nullable = false)
    private UUID transactionId;

    @Column(name = "customer_id", nullable = false, length = 64)
    private String customerId;

    @Column(name = "raised_at", nullable = false)
    private Instant raisedAt;

    @Column(name = "deadline", nullable = false)
    private Instant deadline;

    @Column(name = "discharged_at")
    private Instant dischargedAt;

    @Column(name = "breach_recorded_at")
    private Instant breachRecordedAt;

    protected AlertObligationJpaEntity() {
        // JPA
    }

    AlertObligationJpaEntity(UUID alertId, UUID transactionId, String customerId,
                             Instant raisedAt, Instant deadline,
                             Instant dischargedAt, Instant breachRecordedAt) {
        this.alertId = alertId;
        this.transactionId = transactionId;
        this.customerId = customerId;
        this.raisedAt = raisedAt;
        this.deadline = deadline;
        this.dischargedAt = dischargedAt;
        this.breachRecordedAt = breachRecordedAt;
    }

    UUID getAlertId()                { return alertId; }
    UUID getTransactionId()          { return transactionId; }
    String getCustomerId()           { return customerId; }
    Instant getRaisedAt()            { return raisedAt; }
    Instant getDeadline()            { return deadline; }
    Instant getDischargedAt()        { return dischargedAt; }
    Instant getBreachRecordedAt()    { return breachRecordedAt; }
}
