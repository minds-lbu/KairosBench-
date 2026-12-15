package com.erp.inventory.infrastructure.web;

import com.erp.inventory.application.GoodsMovement;
import com.erp.inventory.application.StockLocationDefaults;
import com.erp.inventory.domain.model.*;
import com.erp.inventory.infrastructure.LedgerUseCases;
import com.erp.inventory.infrastructure.web.LedgerViews.*;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * Inbound adapter for the material ledger — posting movements, reversing them, and
 * running recounts.
 *
 * <p>Mounted under {@code /stock} alongside the original contract rather than replacing
 * it: the flat {@code /stock} endpoints the Class-A saga uses are untouched, so switching
 * {@code ERP_DEPTH} changes what happens behind them, not their shape.
 */
@RestController
@RequestMapping("/stock")
public class LedgerController {

    private final LedgerUseCases ledger;

    public LedgerController(LedgerUseCases ledger) { this.ledger = ledger; }

    // ---- movements ------------------------------------------------------

    @PostMapping("/movements")
    @ResponseStatus(HttpStatus.CREATED)
    public DocumentView post(@RequestBody Map<String, Object> body) {
        return DocumentView.of(ledger.post(toMovement(body)));
    }

    @PostMapping("/movements/{number}/reverse")
    public DocumentView reverse(@PathVariable String number, @RequestBody(required = false) Map<String, Object> body) {
        String by = body == null ? "erp-admin" : String.valueOf(body.getOrDefault("by", "erp-admin"));
        return DocumentView.of(ledger.reverse(new DocumentNumber(number), by));
    }

    // ---- counts ---------------------------------------------------------

    /**
     * Raise a recount. An optional {@code counted} records the observation in the same
     * call and posts the difference immediately — which is what an automated correction
     * is: a count the system performed itself. Keeping it to one call means the IoT
     * actuation path costs the same number of RPCs as the flat upsert it replaces, so
     * Class-C RPC counts stay comparable across actuation modes.
     */
    @PostMapping("/counts")
    @ResponseStatus(HttpStatus.CREATED)
    public CountView openCount(@RequestBody Map<String, Object> body) {
        PhysicalInventoryDocument count = ledger.openCount(segment(body),
                new ReasonCode(str(body, "reason", "PHYSICAL-INVENTORY")),
                SourceClass.valueOf(str(body, "sourceClass", "MANUAL").toUpperCase()),
                body.get("decisionId") == null ? null : String.valueOf(body.get("decisionId")),
                str(body, "by", "erp-admin"));
        if (body.get("counted") != null) {
            count = ledger.recordCount(count.number(), quantity(body, "counted"),
                    str(body, "by", "erp-admin"));
        }
        return CountView.of(count);
    }

    @PostMapping("/counts/{number}")
    public CountView recordCount(@PathVariable String number, @RequestBody Map<String, Object> body) {
        return CountView.of(ledger.recordCount(new DocumentNumber(number),
                quantity(body, "counted"), str(body, "by", "operator")));
    }

    // ---- reads ----------------------------------------------------------

    @GetMapping("/{sku}/position")
    public PositionView position(@PathVariable String sku) {
        return ledger.position(sku).map(PositionView::of)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_IMPLEMENTED,
                        "stock positions require ERP_DEPTH=full"));
    }

    @GetMapping("/{sku}/segments")
    public List<SegmentView> segments(@PathVariable String sku) {
        return ledger.segmentsOf(new Sku(sku)).stream().map(SegmentView::of).toList();
    }

    // ---- request mapping ------------------------------------------------

    private GoodsMovement toMovement(Map<String, Object> body) {
        int code = number(body, "movementType").intValue();
        Object rawLines = body.get("lines");
        if (!(rawLines instanceof List<?> list) || list.isEmpty())
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "at least one line is required");

        List<MaterialDocumentLine> lines = new ArrayList<>(list.size());
        for (Object raw : list) {
            if (!(raw instanceof Map<?, ?> line))
                throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "each line must be an object");
            @SuppressWarnings("unchecked")
            Map<String, Object> l = (Map<String, Object>) line;
            lines.add(new MaterialDocumentLine(segment(l), quantity(l, "quantity"),
                    DebitCredit.valueOf(str(l, "indicator", "DEBIT").toUpperCase())));
        }
        return new GoodsMovement(MovementType.ofCode(code),
                SourceClass.valueOf(str(body, "sourceClass", "MANUAL").toUpperCase()),
                body.get("reason") == null ? null : new ReasonCode(String.valueOf(body.get("reason"))),
                str(body, "createdBy", "erp-admin"),
                body.get("decisionId") == null ? null : String.valueOf(body.get("decisionId")),
                lines);
    }

    /** Any coordinate the caller omits falls back to the configured default. */
    private StockSegmentKey segment(Map<String, Object> body) {
        StockLocationDefaults d = ledger.defaults();
        Plant plant = new Plant(str(body, "plant", d.plant().code()));
        StorageLocation sloc = new StorageLocation(plant,
                str(body, "storageLocation", d.storageLocation().code()));
        StorageBin bin = new StorageBin(sloc, str(body, "bin", d.bin().code()));
        Sku sku = new Sku(str(body, "sku", null));
        StockType type = StockType.valueOf(str(body, "stockType", StockType.UNRESTRICTED.name()).toUpperCase());
        Object batch = body.get("batch");
        return batch == null || String.valueOf(batch).isBlank()
                ? StockSegmentKey.of(sku, bin, type)
                : StockSegmentKey.of(sku, bin, new BatchNumber(String.valueOf(batch)), type);
    }

    private Quantity quantity(Map<String, Object> body, String field) {
        return new Quantity(new BigDecimal(number(body, field).toString()),
                new UnitOfMeasure(str(body, "uom", ledger.defaults().uom().code())));
    }

    private static Number number(Map<String, Object> body, String field) {
        if (body.get(field) instanceof Number n) return n;
        throw new ResponseStatusException(HttpStatus.BAD_REQUEST, field + " is required and must be numeric");
    }

    private static String str(Map<String, Object> body, String field, String fallback) {
        Object v = body.get(field);
        if (v == null || String.valueOf(v).isBlank()) {
            if (fallback == null)
                throw new ResponseStatusException(HttpStatus.BAD_REQUEST, field + " is required");
            return fallback;
        }
        return String.valueOf(v);
    }
}
