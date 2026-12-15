package com.erp.product.infrastructure.web;

import com.erp.product.application.CatalogService.UpsertCommand;
import com.erp.product.domain.model.Money;
import com.erp.product.domain.model.Rate;
import com.erp.product.infrastructure.CatalogUseCases;
import com.erp.product.infrastructure.web.Views.LineQuoteView;
import com.erp.product.infrastructure.web.Views.ProductView;
import org.springframework.web.bind.annotation.*;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/** Inbound web adapter — thin. Preserves the original /products HTTP contract. */
@RestController
@RequestMapping("/products")
public class ProductController {

    private final CatalogUseCases useCases;

    public ProductController(CatalogUseCases useCases) { this.useCases = useCases; }

    @PostMapping
    public ProductView upsert(@RequestBody Map<String, Object> body) {
        UpsertCommand cmd = new UpsertCommand(
                String.valueOf(body.get("sku")),
                str(body.get("name")), str(body.get("description")), str(body.get("category")),
                body.get("price") == null ? null : new Money(dec(body.get("price"))),
                body.get("taxRate") == null ? null : new Rate(dec(body.get("taxRate"))),
                body.get("active") == null ? null : Boolean.parseBoolean(String.valueOf(body.get("active"))));
        return ProductView.of(useCases.upsert(cmd));
    }

    @GetMapping("/{sku}")
    public ProductView get(@PathVariable String sku) { return ProductView.of(useCases.get(sku)); }

    @GetMapping
    public List<ProductView> all(@RequestParam(required = false) String category) {
        return useCases.all(category).stream().map(ProductView::of).toList();
    }

    @PostMapping("/{sku}/quote")
    public LineQuoteView quote(@PathVariable String sku, @RequestBody Map<String, Object> body) {
        int qty = ((Number) body.getOrDefault("quantity", 1)).intValue();
        return LineQuoteView.of(useCases.quote(sku, qty));
    }

    private static String str(Object o) { return o == null ? null : String.valueOf(o); }
    private static BigDecimal dec(Object o) { return new BigDecimal(String.valueOf(o)); }
}
