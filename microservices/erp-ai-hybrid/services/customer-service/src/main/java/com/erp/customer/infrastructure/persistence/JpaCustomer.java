package com.erp.customer.infrastructure.persistence;

import com.erp.customer.domain.model.CustomerStatus;
import com.erp.customer.domain.model.Tier;
import jakarta.persistence.*;

import java.math.BigDecimal;

/** JPA persistence model for a customer (schema unchanged from the original). */
@Entity
@Table(name = "customers")
public class JpaCustomer {
    @Id @GeneratedValue(strategy = GenerationType.IDENTITY)
    Long id;
    String name;
    String email;
    @Enumerated(EnumType.STRING) Tier tier = Tier.STANDARD;
    @Enumerated(EnumType.STRING) CustomerStatus status = CustomerStatus.ACTIVE;
    BigDecimal creditLimit = new BigDecimal("1000.00");
    BigDecimal outstanding = BigDecimal.ZERO;

    public JpaCustomer() {}
}
