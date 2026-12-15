package com.erp.inventory.infrastructure.web;

import com.erp.inventory.application.ColdChainOutcome;
import com.erp.inventory.domain.model.*;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.util.List;

/** Response DTOs for the Phase-5 ledger endpoints. */
public final class LedgerViews {

    private LedgerViews() {}

    public record LineView(String sku, String plant, String storageLocation, String bin, String batch,
                           String stockType, BigDecimal quantity, String uom, String indicator) {
        static LineView of(MaterialDocumentLine l) {
            StockSegmentKey k = l.segment();
            return new LineView(k.sku().value(), k.plant().code(), k.location().code(), k.bin().code(),
                    k.batch().map(BatchNumber::value).orElse(null), k.stockType().name(),
                    l.quantity().amount(), l.quantity().uom().code(), l.indicator().name());
        }
    }

    public record DocumentView(String number, int movementType, String sourceClass, String reason,
                               String createdBy, String decisionId, Instant postedAt, String reversalOf,
                               List<LineView> lines) {
        public static DocumentView of(MaterialDocument d) {
            return new DocumentView(d.number().value(), d.movementType().code(), d.sourceClass().name(),
                    d.reason().map(ReasonCode::value).orElse(null), d.createdBy(),
                    d.decisionId().orElse(null), d.postedAt(),
                    d.reversalOf().map(DocumentNumber::value).orElse(null),
                    d.lines().stream().map(LineView::of).toList());
        }
    }

    public record CountView(String number, String sku, String bin, String batch, String stockType,
                            BigDecimal bookQuantity, BigDecimal countedQuantity, String uom, String status,
                            String reason, String sourceClass, String decisionId, String differenceDocument,
                            BigDecimal variance) {
        public static CountView of(PhysicalInventoryDocument d) {
            StockSegmentKey k = d.segment();
            BigDecimal variance = d.countedQuantity().isPresent() ? d.variance().amount() : null;
            return new CountView(d.number().value(), k.sku().value(), k.bin().path(),
                    k.batch().map(BatchNumber::value).orElse(null), k.stockType().name(),
                    d.bookQuantity().amount(), d.countedQuantity().map(Quantity::amount).orElse(null),
                    d.bookQuantity().uom().code(), d.status().name(), d.reason().value(),
                    d.sourceClass().name(), d.decisionId().orElse(null),
                    d.differenceDocument().map(DocumentNumber::value).orElse(null), variance);
        }
    }

    public record SegmentView(String sku, String bin, String batch, String stockType,
                              BigDecimal onHand, BigDecimal reserved, BigDecimal available, String uom) {
        public static SegmentView of(StockSegment s) {
            StockSegmentKey k = s.key();
            return new SegmentView(k.sku().value(), k.bin().path(),
                    k.batch().map(BatchNumber::value).orElse(null), k.stockType().name(),
                    s.onHand().amount(), s.reserved().amount(), s.available().amount(),
                    s.onHand().uom().code());
        }
    }

    public record PositionView(String sku, String plant, BigDecimal onHand, BigDecimal reserved,
                               BigDecimal available, BigDecimal unavailable, String uom) {
        public static PositionView of(StockPosition p) {
            return new PositionView(p.sku().value(), p.plant().code(), p.onHand().amount(),
                    p.reserved().amount(), p.available().amount(), p.unavailable().amount(),
                    p.onHand().uom().code());
        }
    }

    public record BatchView(String sku, String number, LocalDate manufacturedOn, LocalDate expiresOn,
                            String status, String restrictionReason) {
        public static BatchView of(Batch b) {
            return new BatchView(b.sku().value(), b.number().value(), b.manufacturedOn(), b.expiresOn(),
                    b.status().name(), b.restrictionReason().map(ReasonCode::value).orElse(null));
        }
    }

    public record ColdChainView(String batch, String action, BigDecimal accumulatedDegreeMinutes,
                                BigDecimal budgetDegreeMinutes, BigDecimal headroomDegreeMinutes,
                                String document) {
        public static ColdChainView of(ColdChainOutcome o) {
            return new ColdChainView(o.batch().value(), o.action().name(),
                    o.assessment().map(a -> a.accumulated().value()).orElse(null),
                    o.assessment().map(a -> a.budget().value()).orElse(null),
                    o.assessment().map(a -> a.headroom().value()).orElse(null),
                    o.document().map(DocumentNumber::value).orElse(null));
        }
    }
}
