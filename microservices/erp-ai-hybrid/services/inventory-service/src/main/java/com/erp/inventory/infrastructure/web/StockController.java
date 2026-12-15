package com.erp.inventory.infrastructure.web;

import com.erp.inventory.application.InventoryService.ReserveResult;
import com.erp.inventory.application.InventoryService.TransitionResult;
import com.erp.inventory.infrastructure.InventoryUseCases;
import com.erp.inventory.infrastructure.web.Views.*;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/** Inbound web adapter — thin. Preserves the original /stock HTTP contract. */
@RestController
@RequestMapping("/stock")
public class StockController {

    private final InventoryUseCases useCases;

    public StockController(InventoryUseCases useCases) { this.useCases = useCases; }

    @PostMapping
    public StockView upsert(@RequestBody Map<String, Object> body) {
        String sku = String.valueOf(body.get("sku"));
        int qty = ((Number) body.getOrDefault("quantity", 0)).intValue();
        String warehouse = body.get("warehouse") == null ? null : String.valueOf(body.get("warehouse"));
        Integer threshold = body.get("reorderThreshold") == null ? null
                : ((Number) body.get("reorderThreshold")).intValue();
        return StockView.of(useCases.upsert(sku, qty, warehouse, threshold));
    }

    @GetMapping("/{sku}")
    public StockView get(@PathVariable String sku) { return StockView.of(useCases.get(sku)); }

    @GetMapping
    public List<StockView> all() { return useCases.all().stream().map(StockView::of).toList(); }

    @PostMapping("/{sku}/reserve")
    public Map<String, Object> reserve(@PathVariable String sku, @RequestBody Map<String, Object> body) {
        int qty = ((Number) body.getOrDefault("quantity", 1)).intValue();
        String orderId = body.get("orderId") == null ? null : String.valueOf(body.get("orderId"));
        ReserveResult r = useCases.reserve(sku, qty, orderId);
        return Map.of("reservationId", r.reservation().id(), "sku", sku, "quantity", qty,
                "expiresAt", r.reservation().expiresAt().toString(), "remainingAvailable", r.remainingAvailable());
    }

    @PostMapping("/reservations/{id}/release")
    public Map<String, Object> release(@PathVariable long id) { return transition(useCases.release(id)); }

    @PostMapping("/reservations/{id}/commit")
    public Map<String, Object> commit(@PathVariable long id) { return transition(useCases.commit(id)); }

    @GetMapping("/reservations/{id}")
    public ReservationView reservation(@PathVariable long id) {
        return ReservationView.of(useCases.reservation(id));
    }

    @GetMapping("/{sku}/ledger")
    public List<MovementView> ledger(@PathVariable String sku) {
        return useCases.ledger(sku).stream().map(MovementView::of).toList();
    }

    private Map<String, Object> transition(TransitionResult t) {
        return Map.of("reservationId", t.reservation().id(), "status", t.reservation().status().name(),
                "sku", t.reservation().sku().value(), "available", t.available(), "onHand", t.onHand());
    }
}
