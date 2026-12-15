package com.erp.product.application;

import com.erp.product.domain.model.*;
import com.erp.product.domain.port.Products;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.util.*;

import static org.assertj.core.api.Assertions.*;

/** Outside-in test of the catalog use cases against an in-memory fake. */
class CatalogServiceTest {

    private FakeProducts repo;
    private CatalogService svc;

    @BeforeEach
    void setUp() {
        repo = new FakeProducts();
        svc = new CatalogService(repo);
        svc.upsert(new CatalogService.UpsertCommand("SKU-1", "Widget", "d", "tools",
                Money.of("100.00"), Rate.of("0.08"), true));
    }

    @Test
    void upsertCreatesThenUpdatesInPlace() {
        svc.upsert(new CatalogService.UpsertCommand("SKU-1", null, null, null, Money.of("120.00"), null, null));
        assertThat(svc.get("SKU-1").price()).isEqualTo(Money.of("120.00"));
        assertThat(svc.get("SKU-1").name()).isEqualTo("Widget");   // unchanged fields preserved
    }

    @Test
    void quoteDelegatesToTheAggregate() {
        LineQuote q = svc.quote("SKU-1", 10);
        assertThat(q.lineSubtotal()).isEqualTo(Money.of("950.00"));
    }

    @Test
    void quoteUnknownSkuIs404() {
        assertThatThrownBy(() -> svc.quote("NOPE", 1)).isInstanceOf(ProductNotFound.class);
    }

    @Test
    void quoteInactiveIs409() {
        svc.upsert(new CatalogService.UpsertCommand("SKU-1", null, null, null, null, null, false));
        assertThatThrownBy(() -> svc.quote("SKU-1", 1)).isInstanceOf(ProductInactive.class);
    }

    @Test
    void allFiltersByCategory() {
        svc.upsert(new CatalogService.UpsertCommand("SKU-2", "Gadget", "d", "toys",
                Money.of("5.00"), Rate.of("0.08"), true));
        assertThat(svc.all("tools")).extracting(Product::sku).containsExactly("SKU-1");
        assertThat(svc.all(null)).hasSize(2);
    }

    static class FakeProducts implements Products {
        final Map<String, Product> store = new LinkedHashMap<>();
        public Product save(Product p) { store.put(p.sku(), p); return p; }
        public Optional<Product> findBySku(String sku) { return Optional.ofNullable(store.get(sku)); }
        public List<Product> findAll() { return new ArrayList<>(store.values()); }
        public List<Product> findByCategory(String category) {
            return store.values().stream().filter(p -> category.equals(p.category())).toList();
        }
    }
}
