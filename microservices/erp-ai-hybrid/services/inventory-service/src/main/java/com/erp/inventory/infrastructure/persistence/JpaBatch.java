package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.BatchStatus;
import jakarta.persistence.*;

import java.time.LocalDate;

/** Batch master: identity, dates, and the quality judgement standing over the lot. */
@Entity
@Table(name = "batches", indexes = @Index(name = "ix_batch_number", columnList = "batch_number", unique = true))
public class JpaBatch {

    @Id @GeneratedValue(strategy = GenerationType.IDENTITY)
    Long id;

    @Column(nullable = false) String sku;
    @Column(name = "batch_number", nullable = false) String number;
    @Column(name = "manufactured_on", nullable = false) LocalDate manufacturedOn;
    @Column(name = "expires_on", nullable = false) LocalDate expiresOn;
    @Enumerated(EnumType.STRING) @Column(nullable = false) BatchStatus status;
    @Column(name = "restriction_reason") String restrictionReason;

    public JpaBatch() {}
}
