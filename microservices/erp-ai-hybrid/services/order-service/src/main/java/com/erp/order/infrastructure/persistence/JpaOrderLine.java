package com.erp.order.infrastructure.persistence;

import jakarta.persistence.*;

import java.math.BigDecimal;

@Entity
@Table(name = "order_lines")
public class JpaOrderLine {
    @Id @GeneratedValue(strategy = GenerationType.IDENTITY)
    Long id;
    String sku;
    int quantity;
    BigDecimal unitPrice;
    BigDecimal discountRate;     // volume discount from the catalog
    BigDecimal lineSubtotal;
    Long reservationId;

    public JpaOrderLine() {}
}
