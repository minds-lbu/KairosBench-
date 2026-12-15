package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.SourceClass;
import jakarta.persistence.*;

import java.time.Instant;
import java.util.ArrayList;
import java.util.List;

/**
 * The ledger. Append-only in practice: a posting is never edited, only reversed by a
 * counter-document that points back at it through {@code reversal_of}.
 *
 * <p>{@code source_class} is the research column — it makes "how much stock did an AI
 * decision move, and how often was it wrong?" a SQL query rather than trace mining.
 */
@Entity
@Table(name = "material_documents", indexes = {
        @Index(name = "ix_matdoc_number", columnList = "doc_number", unique = true),
        @Index(name = "ix_matdoc_source", columnList = "source_class")})
public class JpaMaterialDocument {

    @Id @GeneratedValue(strategy = GenerationType.IDENTITY)
    Long id;

    @Column(name = "doc_number", nullable = false) String number;
    @Column(name = "movement_type", nullable = false) int movementType;
    @Enumerated(EnumType.STRING) @Column(name = "source_class", nullable = false) SourceClass sourceClass;
    String reason;
    @Column(name = "created_by", nullable = false) String createdBy;
    @Column(name = "decision_id") String decisionId;
    @Column(name = "posted_at", nullable = false) Instant postedAt;
    @Column(name = "reversal_of") String reversalOf;

    @OneToMany(cascade = CascadeType.ALL, orphanRemoval = true, fetch = FetchType.EAGER)
    @JoinColumn(name = "document_id", nullable = false)
    @OrderBy("lineNo")
    List<JpaMaterialDocumentLine> lines = new ArrayList<>();

    public JpaMaterialDocument() {}
}
