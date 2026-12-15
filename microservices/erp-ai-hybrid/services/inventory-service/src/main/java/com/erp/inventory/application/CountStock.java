package com.erp.inventory.application;

import com.erp.inventory.domain.model.*;
import com.erp.inventory.domain.port.DocumentNumbers;
import com.erp.inventory.domain.port.PhysicalInventoryDocuments;
import com.erp.inventory.domain.port.StockSegments;

import java.time.Clock;
import java.util.List;

/**
 * The recount loop: raise a count against a segment, record what was found, post the
 * difference as a coded surplus or loss.
 *
 * <p>This is the machinery behind {@code FLAG_FOR_COUNT} on the actuation path. It is
 * deliberately neutral between C0 and C1 — both classes can reach this outcome, and both
 * post through here, so the only thing that differs between the arms is <em>when</em> each
 * chooses to count rather than adjust. Giving either class an outcome the other could not
 * reach would confound the paired comparison.
 */
public class CountStock {

    private final PhysicalInventoryDocuments counts;
    private final StockSegments segments;
    private final PostGoodsMovement posting;
    private final DocumentNumbers numbers;
    private final Clock clock;

    public CountStock(PhysicalInventoryDocuments counts, StockSegments segments, PostGoodsMovement posting,
                      DocumentNumbers numbers, Clock clock) {
        this.counts = counts;
        this.segments = segments;
        this.posting = posting;
        this.numbers = numbers;
        this.clock = clock;
    }

    /**
     * Raise a recount. The current on-hand is frozen as the book figure, and <b>no stock
     * moves</b> — that is the whole point of counting rather than adjusting.
     */
    public PhysicalInventoryDocument open(StockSegmentKey segment, ReasonCode reason,
                                          SourceClass sourceClass, String decisionId, String openedBy) {
        StockSegment stock = segments.find(segment).orElseThrow(() -> new StockSegmentNotFound(segment));
        return counts.save(PhysicalInventoryDocument.open(numbers.next(), segment, stock.onHand(),
                reason, sourceClass, decisionId, openedBy, clock.instant()));
    }

    /**
     * Record what was counted and post the difference. A count that matches the book
     * closes the document without a posting — a zero-line document is not a valid
     * material document, and inventing one would put noise in the ledger.
     */
    public PhysicalInventoryDocument recordCount(DocumentNumber number, Quantity counted, String countedBy) {
        PhysicalInventoryDocument count = counts.byNumber(number)
                .orElseThrow(() -> new PhysicalInventoryNotFound(number));
        count.recordCount(counted, countedBy, clock.instant());

        DocumentNumber difference = null;
        if (count.hasVariance()) {
            difference = postDifference(count, countedBy).number();
        }
        count.markPosted(difference);
        return counts.save(count);
    }

    private MaterialDocument postDifference(PhysicalInventoryDocument count, String by) {
        SegmentDelta variance = count.variance();
        MovementType type = variance.isIncrease() ? MovementType.PI_SURPLUS : MovementType.PI_LOSS;
        DebitCredit indicator = variance.isIncrease() ? DebitCredit.DEBIT : DebitCredit.CREDIT;
        return posting.post(new GoodsMovement(type, count.sourceClass(), count.reason(), by,
                count.decisionId().orElse(null),
                List.of(new MaterialDocumentLine(count.segment(), variance.magnitude(), indicator))));
    }
}
