package com.alexbank.aml.monitoring.infrastructure.persistence;

import com.alexbank.aml.monitoring.application.port.AlertObligationRepository;
import com.alexbank.aml.monitoring.domain.model.AlertId;
import com.alexbank.aml.monitoring.domain.model.AlertObligation;
import com.alexbank.aml.monitoring.domain.model.TransactionId;
import org.springframework.data.domain.Limit;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import org.springframework.stereotype.Component;

import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

interface AlertObligationJpaRepository extends JpaRepository<AlertObligationJpaEntity, UUID> {

    /**
     * Past deadline, undischarged, breach not yet counted.
     *
     * Ordered oldest-first so the longest-breached obligations are counted
     * first when a backlog exceeds one batch — under a sustained fault the
     * backlog will exceed the batch, and counting newest-first would leave the
     * worst breaches uncounted indefinitely.
     */
    @Query("""
           SELECT o FROM AlertObligationJpaEntity o
           WHERE o.deadline < :asOf
             AND o.dischargedAt IS NULL
             AND o.breachRecordedAt IS NULL
           ORDER BY o.deadline ASC
           """)
    List<AlertObligationJpaEntity> findUncountedBreaches(@Param("asOf") Instant asOf,
                                                         Limit limit);

    @Query("""
           SELECT COUNT(o) FROM AlertObligationJpaEntity o
           WHERE o.dischargedAt IS NULL AND o.deadline >= :asOf
           """)
    long countOutstanding(@Param("asOf") Instant asOf);

    @Query("""
           SELECT COUNT(o) FROM AlertObligationJpaEntity o
           WHERE o.dischargedAt IS NULL AND o.deadline < :asOf
           """)
    long countOverdue(@Param("asOf") Instant asOf);
}

@Component
class AlertObligationRepositoryAdapter implements AlertObligationRepository {

    private final AlertObligationJpaRepository jpa;

    AlertObligationRepositoryAdapter(AlertObligationJpaRepository jpa) {
        this.jpa = jpa;
    }

    @Override
    public void save(AlertObligation obligation) {
        jpa.save(new AlertObligationJpaEntity(
                obligation.alertId().value(),
                obligation.transactionId().value(),
                obligation.customerId(),
                obligation.raisedAt(),
                obligation.deadline(),
                obligation.dischargedAt(),
                obligation.breachRecordedAt()
        ));
    }

    @Override
    public Optional<AlertObligation> findByAlertId(AlertId alertId) {
        return jpa.findById(alertId.value()).map(this::toDomain);
    }

    @Override
    public List<AlertObligation> findUncountedBreaches(Instant asOf, int limit) {
        return jpa.findUncountedBreaches(asOf, Limit.of(limit))
                .stream()
                .map(this::toDomain)
                .toList();
    }

    @Override
    public long countOutstanding(Instant asOf) {
        return jpa.countOutstanding(asOf);
    }

    @Override
    public long countOverdue(Instant asOf) {
        return jpa.countOverdue(asOf);
    }

    private AlertObligation toDomain(AlertObligationJpaEntity e) {
        return new AlertObligation(
                new AlertId(e.getAlertId()),
                new TransactionId(e.getTransactionId()),
                e.getCustomerId(),
                e.getRaisedAt(),
                e.getDeadline(),
                e.getDischargedAt(),
                e.getBreachRecordedAt()
        );
    }
}
