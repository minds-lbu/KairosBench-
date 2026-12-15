package com.erp.product.domain.port;

import com.erp.product.domain.model.Product;

import java.util.List;
import java.util.Optional;

/** Outbound port for {@link Product} catalog persistence. */
public interface Products {
    Product save(Product product);
    Optional<Product> findBySku(String sku);
    List<Product> findAll();
    List<Product> findByCategory(String category);
}
