package com.erp.customer.infrastructure.config;

import com.erp.customer.application.CustomerService;
import com.erp.customer.domain.port.Customers;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/** Composition root — wires the framework-light application service. */
@Configuration
public class CustomerConfig {
    @Bean CustomerService customerService(Customers customers) { return new CustomerService(customers); }
}
