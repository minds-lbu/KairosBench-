package com.erp.inventory.application;

import com.erp.inventory.domain.model.*;
import com.erp.inventory.domain.port.DocumentNumbers;
import com.erp.inventory.domain.port.MaterialDocuments;
import com.erp.inventory.domain.port.StockSegments;

import java.time.Clock;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

/**
 * Posts goods movements — the single way stock changes once {@code ERP_DEPTH=full}.
 *
 * <p>Framework-free on purpose: the transactional facade lives in infrastructure,
 * so this class is unit-tested against in-memory port fakes. It does not rely on a
 * surrounding transaction for correctness — {@link #applyAndSave} validates every
 * segment a document touches <b>before</b> mutating any of them, so a document that
 * cannot post in full leaves the projection exactly as it was.
 */
public class PostGoodsMovement {

    private final MaterialDocuments documents;
    private final StockSegments segments;
    private final DocumentNumbers numbers;
    private final Clock clock;

    public PostGoodsMovement(MaterialDocuments documents, StockSegments segments,
                             DocumentNumbers numbers, Clock clock) {
        this.documents = documents;
        this.segments = segments;
        this.numbers = numbers;
        this.clock = clock;
    }

    /** Post a movement: build the document (which validates it), then project it onto stock. */
    public MaterialDocument post(GoodsMovement command) {
        MaterialDocumentBuilder builder = MaterialDocument
                .builder(numbers.next(), command.movementType())
                .sourceClass(command.sourceClass())
                .reason(command.reason())
                .createdBy(command.createdBy())
                .decisionId(command.decisionId())
                .postedAt(clock.instant());
        command.lines().forEach(builder::line);
        return applyAndSave(builder.post());
    }

    /**
     * Undo a posting with a counter-document. Nothing is edited or deleted: the
     * original stays in the ledger and the reversal points at it, which is what makes
     * an AI-proposed movement a bounded, reversible action rather than a silent edit.
     */
    public MaterialDocument reverse(DocumentNumber original, String reversedBy) {
        MaterialDocument document = documents.byNumber(original)
                .orElseThrow(() -> new MaterialDocumentNotFound(original));
        return applyAndSave(document.reverse(numbers.next(), reversedBy, clock.instant()));
    }

    private MaterialDocument applyAndSave(MaterialDocument document) {
        List<SegmentDelta> deltas = document.netEffect();
        Map<StockSegmentKey, StockSegment> touched = new LinkedHashMap<>();

        // Phase 1 — resolve and check every segment. No mutation yet.
        for (SegmentDelta delta : deltas) {
            touched.put(delta.segment(), checked(delta));
        }
        // Phase 2 — the whole document is known to apply, so apply it.
        for (SegmentDelta delta : deltas) {
            touched.get(delta.segment()).apply(delta);
        }
        // Phase 3 — persist the ledger entry and the projection it produced.
        documents.save(document);
        touched.values().forEach(segments::save);
        return document;
    }

    private StockSegment checked(SegmentDelta delta) {
        Optional<StockSegment> existing = segments.findForUpdate(delta.segment());
        if (existing.isEmpty() && delta.isDecrease()) throw new StockSegmentNotFound(delta.segment());
        StockSegment segment = existing.orElseGet(() -> StockSegment.empty(delta.segment(), delta.uom()));
        segment.checkCanApply(delta);
        return segment;
    }
}
