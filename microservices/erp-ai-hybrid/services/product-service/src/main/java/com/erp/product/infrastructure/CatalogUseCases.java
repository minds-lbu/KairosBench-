package com.erp.product.infrastructure;

import com.erp.product.application.CatalogService;
import com.erp.product.domain.model.LineQuote;
import com.erp.product.domain.model.Product;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

/** Transactional facade over the framework-light {@link CatalogService}. */
@Service
public class CatalogUseCases {

    private final CatalogService svc;

    public CatalogUseCases(CatalogService svc) { this.svc = svc; }

    @Transactional
    public Product upsert(CatalogService.UpsertCommand cmd) { return svc.upsert(cmd); }

    @Transactional(readOnly = true)
    public Product get(String sku) { return svc.get(sku); }

    @Transactional(readOnly = true)
    public List<Product> all(String category) { return svc.all(category); }

    @Transactional(readOnly = true)
    public LineQuote quote(String sku, int quantity) { return svc.quote(sku, quantity); }
}
