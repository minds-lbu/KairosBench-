package com.erp.order.domain.model;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Nested;

import java.util.List;

import static org.assertj.core.api.Assertions.*;

class OrderTest {

    private static final ShippingPolicy POLICY =
            new ShippingPolicy(Money.of("50.00"), Money.of("5.00"));
    private static final CustomerId CUST = new CustomerId(1);

    private static LineQuote quote(String sku, int qty, String unit, String vol, String lineSub, String tax) {
        return new LineQuote(sku, qty, Money.of(unit), Rate.of(vol), Money.of(lineSub), Rate.of(tax));
    }

    @Nested
    class Pricing {

        @Test
        void goldTierSingleLine_appliesTierDiscountAndTaxOnDiscountedPortion_freeShipping() {
            Order o = Order.place(CUST,
                    List.of(quote("SKU-100", 1, "100.00", "0", "100.00", "0.10")),
                    Rate.of("0.10"), POLICY);

            assertThat(o.subtotal()).isEqualTo(Money.of("100.00"));
            assertThat(o.discount()).isEqualTo(Money.of("10.00"));   // 100 * 10%
            assertThat(o.tax()).isEqualTo(Money.of("9.00"));         // 100 * 0.9 * 0.10
            assertThat(o.shipping()).isEqualTo(Money.ZERO);          // discounted 90 >= 50
            assertThat(o.total()).isEqualTo(Money.of("99.00"));      // 90 + 9 + 0
            assertThat(o.status()).isEqualTo(OrderStatus.CREATED);
        }

        @Test
        void smallOrder_belowThreshold_chargesShippingFee() {
            Order o = Order.place(CUST,
                    List.of(quote("SKU-1", 1, "20.00", "0", "20.00", "0")),
                    Rate.ZERO, POLICY);

            assertThat(o.discount()).isEqualTo(Money.ZERO);
            assertThat(o.shipping()).isEqualTo(Money.of("5.00"));
            assertThat(o.total()).isEqualTo(Money.of("25.00"));      // 20 + 0 + 5
        }

        @Test
        void multiLine_silverTier_sumsLineTaxThenAppliesSubtotalDiscount() {
            Order o = Order.place(CUST, List.of(
                    quote("A", 1, "30.00", "0", "30.00", "0.10"),
                    quote("B", 1, "40.00", "0", "40.00", "0.05")),
                    Rate.of("0.05"), POLICY);

            assertThat(o.subtotal()).isEqualTo(Money.of("70.00"));
            assertThat(o.tax()).isEqualTo(Money.of("4.75"));         // 2.85 + 1.90
            assertThat(o.discount()).isEqualTo(Money.of("3.50"));    // 70 * 5%
            assertThat(o.total()).isEqualTo(Money.of("71.25"));      // 66.50 + 4.75
            assertThat(o.lines()).hasSize(2);
        }

        @Test
        void rejectsEmptyOrder() {
            assertThatThrownBy(() -> Order.place(CUST, List.of(), Rate.ZERO, POLICY))
                    .isInstanceOf(IllegalArgumentException.class);
        }
    }

    @Nested
    class Lifecycle {

        private Order created() {
            return Order.place(CUST, List.of(quote("A", 1, "100.00", "0", "100.00", "0")), Rate.ZERO, POLICY);
        }

        @Test
        void confirmMovesCreatedToConfirmed() {
            Order o = created();
            o.confirm();
            assertThat(o.status()).isEqualTo(OrderStatus.CONFIRMED);
        }

        @Test
        void cannotConfirmTwice() {
            Order o = created();
            o.confirm();
            assertThatThrownBy(o::confirm).isInstanceOf(IllegalOrderTransition.class);
        }

        @Test
        void advancesThroughTheFullPipeline() {
            Order o = created();
            o.confirm();
            assertThat(o.advance()).isEqualTo(OrderStatus.PICKING);
            assertThat(o.advance()).isEqualTo(OrderStatus.PACKED);
            assertThat(o.advance()).isEqualTo(OrderStatus.SHIPPED);
            assertThat(o.advance()).isEqualTo(OrderStatus.DELIVERED);
        }

        @Test
        void cannotAdvanceBeyondDelivered() {
            Order o = created();
            o.confirm();
            o.advance(); o.advance(); o.advance(); o.advance();  // DELIVERED
            assertThatThrownBy(o::advance).isInstanceOf(IllegalOrderTransition.class);
        }

        @Test
        void cancelAllowedBeforeShipmentAndIsIdempotent() {
            Order o = created();
            o.confirm();
            o.cancel();
            assertThat(o.status()).isEqualTo(OrderStatus.CANCELLED);
            assertThatCode(o::cancel).doesNotThrowAnyException();   // idempotent
        }

        @Test
        void cannotCancelAfterShipment() {
            Order o = created();
            o.confirm();
            o.advance(); o.advance(); o.advance();                 // SHIPPED
            assertThatThrownBy(o::cancel).isInstanceOf(IllegalOrderTransition.class);
        }

        @Test
        void exposesReservationIdsToCommitOnShip() {
            Order o = created();
            o.assignReservation("A", 42L);
            assertThat(o.reservationIds()).containsExactly(42L);
        }
    }
}
