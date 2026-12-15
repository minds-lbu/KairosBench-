package com.erp.inventory.application;

import com.erp.inventory.domain.model.*;
import com.erp.inventory.domain.port.Batches;
import com.erp.inventory.domain.port.StockSegments;
import com.erp.inventory.domain.port.TemperatureHistory;
import com.erp.inventory.domain.service.ColdChainMonitor;

import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.util.List;
import java.util.Optional;
import java.util.stream.Stream;

/**
 * Assesses a batch's cold chain and carries the verdict into stock.
 *
 * <p>The second decision shape in the study (docs/iot/hardware.md §1): cumulative
 * exposure over a rolling window rather than one instantaneous number. This class is
 * the <b>C0 arm</b> when constructed with {@link SourceClass#C0} — a deterministic
 * budget rule. The C1 arm reaches the same three outcomes through a RAG decision via
 * llm-gateway and posts through this same path, so the paired comparison differs only
 * in how the verdict was reached.
 *
 * <p>Nothing here edits stock. The batch decides; a posted movement moves the
 * quantities; the two are joined by {@code decisionId} on the document.
 */
public class AssessColdChain {

    static final ReasonCode EXCURSION = new ReasonCode("COLD-CHAIN-EXCURSION");
    static final ReasonCode EXPIRED = new ReasonCode("EXPIRED");

    private final Batches batches;
    private final TemperatureHistory temperatures;
    private final StockSegments segments;
    private final PostGoodsMovement posting;
    private final ColdChainMonitor monitor;
    private final SourceClass sourceClass;
    private final Clock clock;

    public AssessColdChain(Batches batches, TemperatureHistory temperatures, StockSegments segments,
                           PostGoodsMovement posting, ColdChainMonitor monitor,
                           SourceClass sourceClass, Clock clock) {
        this.batches = batches;
        this.temperatures = temperatures;
        this.segments = segments;
        this.posting = posting;
        this.monitor = monitor;
        this.sourceClass = sourceClass;
        this.clock = clock;
    }

    /**
     * Judge one batch. Expiry is checked before exposure — a batch past its date is
     * written off however well it was kept, and no amount of good refrigeration
     * makes it saleable again.
     */
    public ColdChainOutcome assess(BatchNumber number, String by) {
        Batch batch = load(number);
        Instant now = clock.instant();

        // Anything already quarantined, blocked or scrapped has had its decision made.
        // Re-deciding would post the movement a second time.
        if (batch.status() != BatchStatus.UNRESTRICTED) {
            return new ColdChainOutcome(number, ColdChainAction.NONE, Optional.empty(), Optional.empty());
        }

        if (batch.isExpired(LocalDate.ofInstant(now, clock.getZone()))) {
            batch.scrap(EXPIRED);
            batches.save(batch);
            Optional<DocumentNumber> doc = postIfAny(MovementType.SCRAP, EXPIRED, by, scrapLines(number));
            return new ColdChainOutcome(number, ColdChainAction.SCRAPPED, Optional.empty(), doc);
        }

        ExposureAssessment exposure = monitor.assess(
                temperatures.forBatch(number, now.minus(monitor.policy().window())), now);
        if (exposure.withinBudget()) {
            return new ColdChainOutcome(number, ColdChainAction.NONE, Optional.of(exposure), Optional.empty());
        }

        batch.quarantine(EXCURSION);
        batches.save(batch);
        Optional<DocumentNumber> doc = postIfAny(MovementType.QUARANTINE_STOCK, EXCURSION, by,
                transferLines(number, StockType.UNRESTRICTED, StockType.QUALITY_INSPECTION));
        return new ColdChainOutcome(number, ColdChainAction.QUARANTINED, Optional.of(exposure), doc);
    }

    /** Inspection passed: return the batch and its quarantined stock to use. */
    public ColdChainOutcome release(BatchNumber number, String by) {
        Batch batch = load(number);
        batch.release();                       // the aggregate rejects an illegal transition
        batches.save(batch);
        Optional<DocumentNumber> doc = postIfAny(MovementType.RELEASE_FROM_INSPECTION, null, by,
                transferLines(number, StockType.QUALITY_INSPECTION, StockType.UNRESTRICTED));
        return new ColdChainOutcome(number, ColdChainAction.RELEASED, Optional.empty(), doc);
    }

    private Batch load(BatchNumber number) {
        return batches.byNumber(number).orElseThrow(() -> new BatchNotFound(number));
    }

    /** One credit/debit pair per segment, so the transfer balances by construction. */
    private List<MaterialDocumentLine> transferLines(BatchNumber batch, StockType from, StockType to) {
        return segments.findByBatch(batch).stream()
                .filter(s -> s.key().stockType() == from)
                .filter(s -> s.onHand().isPositive())
                .flatMap(s -> Stream.of(
                        new MaterialDocumentLine(s.key(), s.onHand(), DebitCredit.CREDIT),
                        new MaterialDocumentLine(s.key().withStockType(to), s.onHand(), DebitCredit.DEBIT)))
                .toList();
    }

    private List<MaterialDocumentLine> scrapLines(BatchNumber batch) {
        return segments.findByBatch(batch).stream()
                .filter(s -> s.onHand().isPositive())
                .map(s -> new MaterialDocumentLine(s.key(), s.onHand(), DebitCredit.CREDIT))
                .toList();
    }

    /** A batch whose stock has already gone still gets its status decided — just nothing to post. */
    private Optional<DocumentNumber> postIfAny(MovementType type, ReasonCode reason, String by,
                                               List<MaterialDocumentLine> lines) {
        if (lines.isEmpty()) return Optional.empty();
        MaterialDocument posted = posting.post(
                new GoodsMovement(type, sourceClass, reason, by, null, lines));
        return Optional.of(posted.number());
    }
}
