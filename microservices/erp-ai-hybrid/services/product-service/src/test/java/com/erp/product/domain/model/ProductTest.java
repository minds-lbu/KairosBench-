package com.erp.product.domain.model;

import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.*;

class ProductTest {

    private Product product(boolean active) {
        return Product.create("SKU-100", "Widget", "d", "general", Money.of("100.00"), Rate.of("0.08"), active);
    }

    @Test
    void quoteSingleUnitAppliesNoDiscountAndTax() {
        LineQuote q = product(true).quote(1);
        assertThat(q.discountRate()).isEqualTo(Rate.ZERO);
        assertThat(q.lineSubtotal()).isEqualTo(Money.of("100.00"));
        assertThat(q.taxAmount()).isEqualTo(Money.of("8.00"));
        assertThat(q.lineTotal()).isEqualTo(Money.of("108.00"));
    }

    @Test
    void quoteAppliesFivePercentFromTenUnits() {
        LineQuote q = product(true).quote(10);
        assertThat(q.discountRate()).isEqualTo(Rate.of("0.05"));
        assertThat(q.lineSubtotal()).isEqualTo(Money.of("950.00"));   // 1000 * 0.95
        assertThat(q.taxAmount()).isEqualTo(Money.of("76.00"));       // 950 * 0.08
        assertThat(q.lineTotal()).isEqualTo(Money.of("1026.00"));
    }

    @Test
    void quoteAppliesTenPercentFromFiftyUnits() {
        LineQuote q = product(true).quote(50);
        assertThat(q.discountRate()).isEqualTo(Rate.of("0.10"));
        assertThat(q.lineSubtotal()).isEqualTo(Money.of("4500.00"));  // 5000 * 0.90
        assertThat(q.lineTotal()).isEqualTo(Money.of("4860.00"));     // + 8% tax
    }

    @Test
    void inactiveProductCannotBeQuoted() {
        assertThatThrownBy(() -> product(false).quote(1)).isInstanceOf(ProductInactive.class);
    }

    @Test
    void rejectsNonPositiveQuantity() {
        assertThatThrownBy(() -> product(true).quote(0)).isInstanceOf(IllegalArgumentException.class);
    }
}
