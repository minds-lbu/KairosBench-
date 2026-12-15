package com.erp.customer.infrastructure.web;

import com.erp.customer.domain.model.Customer;
import com.erp.customer.domain.model.CustomerStatus;
import com.erp.customer.domain.model.Money;
import com.erp.customer.domain.model.Tier;
import com.erp.customer.infrastructure.CustomerUseCases;
import org.springframework.web.bind.annotation.*;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/** Inbound web adapter — thin. Preserves the original /customers HTTP contract. */
@RestController
@RequestMapping("/customers")
public class CustomerController {

    private final CustomerUseCases useCases;

    public CustomerController(CustomerUseCases useCases) { this.useCases = useCases; }

    @PostMapping
    public CustomerView create(@RequestBody Map<String, Object> body) {
        Tier tier = body.get("tier") == null ? Tier.STANDARD
                : Tier.valueOf(String.valueOf(body.get("tier")).toUpperCase());
        Money limit = body.get("creditLimit") == null ? Money.of("1000.00")
                : new Money(new BigDecimal(String.valueOf(body.get("creditLimit"))));
        return CustomerView.of(useCases.register(
                String.valueOf(body.getOrDefault("name", "unknown")),
                String.valueOf(body.getOrDefault("email", "")), tier, limit));
    }

    @GetMapping("/{id}")
    public CustomerView get(@PathVariable long id) { return CustomerView.of(useCases.get(id)); }

    @GetMapping
    public List<CustomerView> all() { return useCases.all().stream().map(CustomerView::of).toList(); }

    @PostMapping("/{id}/credit/check")
    public Map<String, Object> creditCheck(@PathVariable long id, @RequestBody Map<String, Object> body) {
        Customer.CreditDecision d = useCases.creditCheck(id, amount(body));
        return Map.of("approved", d.approved(), "availableCredit", d.availableCredit().amount(),
                "discountRate", d.discountRate(), "reason", d.reason());
    }

    @PostMapping("/{id}/credit/charge")
    public CustomerView charge(@PathVariable long id, @RequestBody Map<String, Object> body) {
        return CustomerView.of(useCases.charge(id, amount(body)));
    }

    @PostMapping("/{id}/credit/release")
    public CustomerView release(@PathVariable long id, @RequestBody Map<String, Object> body) {
        return CustomerView.of(useCases.release(id, amount(body)));
    }

    @PatchMapping("/{id}/status")
    public CustomerView setStatus(@PathVariable long id, @RequestBody Map<String, String> body) {
        return CustomerView.of(useCases.changeStatus(id,
                CustomerStatus.valueOf(body.getOrDefault("status", "ACTIVE").toUpperCase())));
    }

    private static Money amount(Map<String, Object> body) {
        return new Money(new BigDecimal(String.valueOf(body.getOrDefault("amount", "0"))));
    }
}
