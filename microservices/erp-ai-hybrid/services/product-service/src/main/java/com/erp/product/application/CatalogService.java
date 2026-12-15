package com.erp.product.application;

import com.erp.product.domain.model.*;
import com.erp.product.domain.port.Products;

import java.util.List;

/** Application service for catalog + pricing use cases (framework-light). */
public class CatalogService {

    private final Products products;

    public CatalogService(Products products) { this.products = products; }

    public record UpsertCommand(String sku, String name, String description, String category,
                                Money price, Rate taxRate, Boolean active) {}

    public Product upsert(UpsertCommand cmd) {
        Product p = products.findBySku(cmd.sku()).orElse(null);
        if (p == null) {
            p = Product.create(cmd.sku(), cmd.name(), cmd.description(), cmd.category(),
                    cmd.price(), cmd.taxRate(), cmd.active() == null || cmd.active());
        } else {
            p.update(cmd.name(), cmd.description(), cmd.category(), cmd.price(), cmd.taxRate(), cmd.active());
        }
        return products.save(p);
    }

    public Product get(String sku) { return require(sku); }

    public List<Product> all(String category) {
        return category == null ? products.findAll() : products.findByCategory(category);
    }

    /** Decomposed line price; throws ProductInactive (409) / ProductNotFound (404). */
    public LineQuote quote(String sku, int quantity) { return require(sku).quote(quantity); }

    private Product require(String sku) {
        return products.findBySku(sku).orElseThrow(() -> new ProductNotFound(sku));
    }
}
