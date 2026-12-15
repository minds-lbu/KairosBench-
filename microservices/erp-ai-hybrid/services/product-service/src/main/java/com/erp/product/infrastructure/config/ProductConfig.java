package com.erp.product.infrastructure.config;

import com.erp.product.application.CatalogService;
import com.erp.product.domain.port.Products;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/** Composition root — wires the framework-light catalog service. */
@Configuration
public class ProductConfig {
    @Bean CatalogService catalogService(Products products) { return new CatalogService(products); }
}
