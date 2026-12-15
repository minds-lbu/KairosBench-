package com.erp.inventory.infrastructure.web;

import com.erp.inventory.domain.model.*;
import com.erp.inventory.infrastructure.LedgerUseCases;
import com.erp.inventory.infrastructure.web.LedgerViews.BatchView;
import com.erp.inventory.infrastructure.web.LedgerViews.ColdChainView;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;

/**
 * Inbound adapter for batches and the cold chain.
 *
 * <p>{@code POST /batches/{n}/readings} is the seam the IoT tier writes probe samples
 * through, and {@code POST /batches/{n}/assess} is where a cold-chain verdict becomes a
 * posted movement. The two are separate calls on purpose: sampling is high-rate and
 * cheap, assessment is a decision, and only the decision reaches the ledger.
 */
@RestController
@RequestMapping("/batches")
public class BatchController {

    private final LedgerUseCases ledger;

    public BatchController(LedgerUseCases ledger) { this.ledger = ledger; }

    @PostMapping
    @ResponseStatus(HttpStatus.CREATED)
    public BatchView create(@RequestBody Map<String, Object> body) {
        return BatchView.of(ledger.createBatch(
                new Sku(str(body, "sku")),
                new BatchNumber(str(body, "batch")),
                LocalDate.parse(str(body, "manufacturedOn")),
                LocalDate.parse(str(body, "expiresOn"))));
    }

    @GetMapping("/{number}")
    public BatchView get(@PathVariable String number) {
        return BatchView.of(ledger.batch(new BatchNumber(number)));
    }

    @GetMapping
    public List<BatchView> bySku(@RequestParam String sku) {
        return ledger.batchesOf(new Sku(sku)).stream().map(BatchView::of).toList();
    }

    /** Record a probe sample. Held in memory only — it is telemetry, not a system-of-record fact. */
    @PostMapping("/{number}/readings")
    public Map<String, Object> record(@PathVariable String number, @RequestBody Map<String, Object> body) {
        Instant at = body.get("at") == null ? Instant.now() : Instant.parse(String.valueOf(body.get("at")));
        if (!(body.get("celsius") instanceof Number c))
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "celsius is required and must be numeric");
        int held = ledger.recordTemperature(new BatchNumber(number),
                new TemperatureReading(at, new Celsius(new BigDecimal(c.toString()))));
        return Map.of("batch", number, "readingsHeld", held);
    }

    /** Assess cumulative exposure and expiry; quarantines, scraps or does nothing. */
    @PostMapping("/{number}/assess")
    public ColdChainView assess(@PathVariable String number,
                                @RequestBody(required = false) Map<String, Object> body) {
        return ColdChainView.of(ledger.assessColdChain(new BatchNumber(number), by(body, "svc-iot")));
    }

    /** Inspection passed: return the batch and its quarantined stock to use. */
    @PostMapping("/{number}/release")
    public ColdChainView release(@PathVariable String number,
                                 @RequestBody(required = false) Map<String, Object> body) {
        return ColdChainView.of(ledger.releaseBatch(new BatchNumber(number), by(body, "quality-officer")));
    }

    private static String by(Map<String, Object> body, String fallback) {
        return body == null || body.get("by") == null ? fallback : String.valueOf(body.get("by"));
    }

    private static String str(Map<String, Object> body, String field) {
        Object v = body.get(field);
        if (v == null || String.valueOf(v).isBlank())
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, field + " is required");
        return String.valueOf(v);
    }
}
