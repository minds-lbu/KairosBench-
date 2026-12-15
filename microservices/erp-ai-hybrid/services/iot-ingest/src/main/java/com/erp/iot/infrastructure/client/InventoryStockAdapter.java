package com.erp.iot.infrastructure.client;

import com.erp.iot.domain.model.DeviceId;
import com.erp.iot.domain.model.RequestClass;
import com.erp.iot.domain.model.Sku;
import com.erp.iot.domain.port.StockActuator;
import com.erp.iot.domain.port.StockBelief;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.web.client.RestClient;

import java.util.HashMap;
import java.util.Map;
import java.util.Optional;

/**
 * Adapter over inventory-service for both halves of the actuation loop: reading the
 * ERP belief, and writing the correction.
 *
 * <h2>Two actuation modes, because the write semantics are an experimental factor</h2>
 *
 * <p>{@code UPSERT} (default) is the original behaviour: both acting outcomes overwrite
 * the quantity through {@code POST /stock}. Every Class-C result collected so far was
 * measured against it, so it stays the default and stays byte-identical.
 *
 * <p>{@code DOCUMENT} posts through the Phase-5 ledger instead, and changes two things a
 * reader must not have to discover by accident:
 * <ul>
 *   <li>every write becomes an auditable, reversible material document tagged with the
 *       request class and the decision id;</li>
 *   <li>{@code FLAG_FOR_COUNT} stops adjusting the book. Under {@code UPSERT} it
 *       silently corrected exactly like {@code ADJUST}; under {@code DOCUMENT} it raises
 *       a recount and leaves the figure alone — which is what the outcome has always
 *       claimed to mean, and which <b>will move the oracle scores</b>.</li>
 * </ul>
 *
 * <p>{@code DOCUMENT} requires {@code ERP_DEPTH=full} in inventory-service; without
 * stock segments there is nothing to count against.
 */
public class InventoryStockAdapter implements StockBelief, StockActuator {

    private static final Logger log = LoggerFactory.getLogger(InventoryStockAdapter.class);

    /** How a correction reaches the ERP. */
    public enum Mode {
        UPSERT, DOCUMENT;

        public static Mode from(String value) {
            return value != null && "document".equalsIgnoreCase(value.trim()) ? DOCUMENT : UPSERT;
        }
    }

    private final RestClient inventory;
    private final Mode mode;
    private final RequestClass requestClass;

    public InventoryStockAdapter(RestClient inventoryClient, Mode mode, RequestClass requestClass) {
        this.inventory = inventoryClient;
        this.mode = mode;
        this.requestClass = requestClass;
    }

    @Override
    public Optional<Integer> onHand(Sku sku) {
        try {
            Map<?, ?> view = inventory.get().uri("/stock/{sku}", sku.value()).retrieve().body(Map.class);
            if (view == null || !(view.get("quantity") instanceof Number q)) return Optional.empty();
            return Optional.of(q.intValue());
        } catch (Exception e) {
            // No belief means no discrepancy can be asserted — never that one exists.
            log.debug("stock belief unavailable for {}: {}", sku, e.toString());
            return Optional.empty();
        }
    }

    @Override
    public Optional<String> correct(Sku sku, DeviceId device, int observedUnits, String reason, String decisionId) {
        return mode == Mode.UPSERT
                ? upsert(sku, observedUnits, reason)
                : count(sku, device, observedUnits, reason, decisionId, true);
    }

    @Override
    public Optional<String> openCount(Sku sku, DeviceId device, int observedUnits, String reason, String decisionId) {
        return mode == Mode.UPSERT
                ? upsert(sku, observedUnits, reason)          // legacy semantics: this corrected too
                : count(sku, device, observedUnits, reason, decisionId, false);
    }

    private Optional<String> upsert(Sku sku, int units, String reason) {
        try {
            inventory.post().uri("/stock")
                    .body(Map.of("sku", sku.value(), "quantity", units))
                    .retrieve().toBodilessEntity();
            log.info("corrected {} to {} units ({})", sku, units, reason);
            return Optional.of("stock:" + sku.value());
        } catch (Exception e) {
            // A failed write is a failed actuation: the discrepancy stays open and the
            // divergence integral keeps charging for it. Do not pretend it succeeded.
            log.warn("stock correction failed for {}: {}", sku, e.toString());
            return Optional.empty();
        }
    }

    /**
     * Open a count against the shelf the device reports for. When {@code record} is true
     * the observation travels in the same call, so inventory-service posts the 701 or 702
     * difference immediately — one RPC either way, which keeps the Class-C RPC count
     * comparable with the upsert path.
     */
    private Optional<String> count(Sku sku, DeviceId device, int observedUnits, String reason,
                                   String decisionId, boolean record) {
        Map<String, Object> body = new HashMap<>();
        body.put("sku", sku.value());
        body.put("bin", device.value());                 // one instrumented shelf is one bin
        body.put("reason", reason == null || reason.isBlank() ? "IOT-DIVERGENCE" : reason);
        body.put("sourceClass", requestClass.name());
        body.put("decisionId", decisionId);
        body.put("by", "svc-iot");
        if (record) body.put("counted", observedUnits);
        try {
            Map<?, ?> view = inventory.post().uri("/stock/counts").body(body).retrieve().body(Map.class);
            String number = view == null || view.get("number") == null ? null : String.valueOf(view.get("number"));
            log.info("{} {} at {} -> count {}", record ? "corrected" : "raised recount",
                    sku, device.value(), number);
            return Optional.ofNullable(number);
        } catch (Exception e) {
            log.warn("count posting failed for {} at {}: {}", sku, device.value(), e.toString());
            return Optional.empty();
        }
    }
}
