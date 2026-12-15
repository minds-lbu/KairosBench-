package com.erp.product.infrastructure.persistence;

import com.erp.product.domain.model.Money;
import com.erp.product.domain.model.Product;
import com.erp.product.domain.model.Rate;
import com.erp.product.domain.port.Products;
import org.springframework.stereotype.Repository;

import java.util.List;
import java.util.Optional;

@Repository
public class ProductsAdapter implements Products {

    private final ProductJpaRepo repo;

    ProductsAdapter(ProductJpaRepo repo) { this.repo = repo; }

    @Override public Product save(Product p) {
        JpaProduct e = repo.findById(p.sku()).orElseGet(JpaProduct::new);
        e.sku = p.sku();
        e.name = p.name();
        e.description = p.description();
        e.category = p.category();
        e.price = p.price().amount();
        e.taxRate = p.taxRate().value();
        e.active = p.active();
        repo.save(e);
        return p;
    }

    @Override public Optional<Product> findBySku(String sku) { return repo.findById(sku).map(this::toDomain); }

    @Override public List<Product> findAll() { return repo.findAll().stream().map(this::toDomain).toList(); }

    @Override public List<Product> findByCategory(String category) {
        return repo.findByCategory(category).stream().map(this::toDomain).toList();
    }

    private Product toDomain(JpaProduct e) {
        return Product.rehydrate(e.sku, e.name, e.description, e.category,
                new Money(e.price), new Rate(e.taxRate), e.active);
    }
}
