package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.*;
import com.erp.inventory.domain.port.MaterialDocuments;
import org.springframework.stereotype.Repository;

import java.util.ArrayList;
import java.util.List;
import java.util.Optional;

/**
 * Adapter implementing {@link MaterialDocuments}.
 *
 * <p>Line order is persisted explicitly ({@code line_no}) rather than left to insertion
 * order: {@code netEffect()} folds lines in sequence, and a reload that reordered them
 * would change nothing about the arithmetic but everything about reproducibility of the
 * ledger view.
 */
@Repository
public class MaterialDocumentsAdapter implements MaterialDocuments {

    private final MaterialDocumentJpaRepo repo;

    MaterialDocumentsAdapter(MaterialDocumentJpaRepo repo) { this.repo = repo; }

    @Override public MaterialDocument save(MaterialDocument document) {
        JpaMaterialDocument e = document.id() == null ? new JpaMaterialDocument()
                : repo.findById(document.id()).orElseGet(JpaMaterialDocument::new);
        e.number = document.number().value();
        e.movementType = document.movementType().code();
        e.sourceClass = document.sourceClass();
        e.reason = document.reason().map(ReasonCode::value).orElse(null);
        e.createdBy = document.createdBy();
        e.decisionId = document.decisionId().orElse(null);
        e.postedAt = document.postedAt();
        e.reversalOf = document.reversalOf().map(DocumentNumber::value).orElse(null);

        e.lines.clear();
        List<MaterialDocumentLine> lines = document.lines();
        for (int i = 0; i < lines.size(); i++) {
            e.lines.add(toEntity(lines.get(i), i + 1));
        }
        JpaMaterialDocument saved = repo.save(e);
        document.assignId(saved.id);
        return document;
    }

    @Override public Optional<MaterialDocument> byNumber(DocumentNumber number) {
        return repo.findByNumber(number.value()).map(this::toDomain);
    }

    private JpaMaterialDocumentLine toEntity(MaterialDocumentLine line, int lineNo) {
        JpaMaterialDocumentLine e = new JpaMaterialDocumentLine();
        StockSegmentKey key = line.segment();
        e.lineNo = lineNo;
        e.sku = key.sku().value();
        e.plant = key.plant().code();
        e.storageLocation = key.location().code();
        e.bin = key.bin().code();
        e.batch = SegmentColumns.batch(key);
        e.stockType = key.stockType();
        e.quantity = line.quantity().amount();
        e.uom = line.quantity().uom().code();
        e.indicator = line.indicator();
        return e;
    }

    private MaterialDocument toDomain(JpaMaterialDocument e) {
        List<MaterialDocumentLine> lines = new ArrayList<>(e.lines.size());
        for (JpaMaterialDocumentLine l : e.lines) {
            lines.add(new MaterialDocumentLine(
                    SegmentColumns.toKey(l.sku, l.plant, l.storageLocation, l.bin, l.batch, l.stockType),
                    new Quantity(l.quantity, new UnitOfMeasure(l.uom)), l.indicator));
        }
        return MaterialDocument.rehydrate(e.id, new DocumentNumber(e.number),
                MovementType.ofCode(e.movementType), e.sourceClass,
                e.reason == null ? null : new ReasonCode(e.reason), e.createdBy, e.decisionId, e.postedAt,
                e.reversalOf == null ? null : new DocumentNumber(e.reversalOf), lines);
    }
}
