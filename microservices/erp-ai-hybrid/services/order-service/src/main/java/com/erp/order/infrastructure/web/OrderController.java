package com.erp.order.infrastructure.web;

import com.erp.order.application.OrderApplicationService.LineCommand;
import com.erp.order.application.OrderApplicationService.NlLookupResult;
import com.erp.order.application.OrderApplicationService.PlaceOrderCommand;
import com.erp.order.infrastructure.OrderUseCases;
import org.springframework.web.bind.annotation.*;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * Inbound web adapter — thin. Parses the request DTO, invokes a use case, and
 * maps the {@link com.erp.order.domain.model.Order} aggregate to an
 * {@link OrderView}. No business logic, no arithmetic, no downstream calls.
 */
@RestController
@RequestMapping("/orders")
public class OrderController {

    private final OrderUseCases useCases;

    public OrderController(OrderUseCases useCases) { this.useCases = useCases; }

    @PostMapping
    public OrderView create(@RequestBody Map<String, Object> body) {
        long customerId = ((Number) body.get("customerId")).longValue();
        return OrderView.of(useCases.place(new PlaceOrderCommand(customerId, parseLines(body))));
    }

    @GetMapping("/{id}")
    public OrderView get(@PathVariable long id) { return OrderView.of(useCases.get(id)); }

    @GetMapping
    public List<OrderView> all() { return useCases.all().stream().map(OrderView::of).toList(); }

    @PostMapping("/{id}/advance")
    public OrderView advance(@PathVariable long id) { return OrderView.of(useCases.advance(id)); }

    @PostMapping("/{id}/cancel")
    public OrderView cancel(@PathVariable long id) { return OrderView.of(useCases.cancel(id)); }

    /** Class A' — natural-language order lookup via the AI path. */
    @PostMapping("/nl-lookup")
    public Map<String, Object> nlLookup(@RequestBody Map<String, String> body) {
        NlLookupResult r = useCases.nlLookup(body.getOrDefault("query", ""));
        if (!r.degraded()) {
            return Map.of("degraded", false,
                    "order", r.order() == null ? Map.of() : OrderView.of(r.order()),
                    "answer", r.answer());
        }
        return Map.of("degraded", true,
                "hint", "AI extraction unavailable; use GET /orders/{id}",
                "gatewayResponse", r.gatewayResponse() == null ? Map.of() : r.gatewayResponse());
    }

    // accept {sku,quantity} (single) or {lines:[{sku,quantity}]}
    @SuppressWarnings("unchecked")
    private List<LineCommand> parseLines(Map<String, Object> body) {
        List<LineCommand> out = new ArrayList<>();
        Object rawLines = body.get("lines");
        if (rawLines instanceof List<?> list && !list.isEmpty()) {
            for (Object o : list) {
                Map<String, Object> m = (Map<String, Object>) o;
                out.add(new LineCommand(String.valueOf(m.get("sku")),
                        ((Number) m.getOrDefault("quantity", 1)).intValue()));
            }
        } else {
            out.add(new LineCommand(String.valueOf(body.get("sku")),
                    ((Number) body.getOrDefault("quantity", 1)).intValue()));
        }
        return out;
    }
}
