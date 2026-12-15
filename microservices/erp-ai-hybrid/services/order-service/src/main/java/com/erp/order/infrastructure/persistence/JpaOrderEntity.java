package com.erp.order.infrastructure.persistence;

import jakarta.persistence.*;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;

/**
 * JPA persistence model for an order — an infrastructure adapter type, kept
 * separate from the {@code Order} domain aggregate. Table/column names are
 * unchanged from the original single-file service so the existing schema and
 * data remain compatible. Lines are eager (small aggregate; open-in-view=false).
 */
@Entity
@Table(name = "orders")
public class JpaOrderEntity {
    @Id @GeneratedValue(strategy = GenerationType.IDENTITY)
    Long id;
    Long customerId;
    String status;
    BigDecimal subtotal;
    BigDecimal discount;
    BigDecimal tax;
    BigDecimal shipping;
    BigDecimal total;
    Instant createdAt;

    @OneToMany(cascade = CascadeType.ALL, orphanRemoval = true, fetch = FetchType.EAGER)
    @JoinColumn(name = "order_id")
    List<JpaOrderLine> lines = new ArrayList<>();

    public JpaOrderEntity() {}
}
