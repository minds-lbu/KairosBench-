package com.erp.inventory.domain.model;

import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.*;

class StockItemTest {

    private StockItem item(int qty) { return StockItem.create(new Sku("SKU-1"), qty); }

    @Test
    void availableIsOnHandMinusReserved() {
        StockItem s = item(10);
        s.hold(3);
        assertThat(s.available()).isEqualTo(7);
        assertThat(s.quantity()).isEqualTo(10);
        assertThat(s.reserved()).isEqualTo(3);
    }

    @Test
    void holdRejectsWhenAvailableIsInsufficient() {
        StockItem s = item(2);
        assertThatThrownBy(() -> s.hold(3)).isInstanceOf(InsufficientStock.class);
        assertThat(s.reserved()).isZero();               // unchanged on failure
    }

    @Test
    void concurrentStyleHoldsCannotOversell() {
        StockItem s = item(5);
        s.hold(3);
        assertThatThrownBy(() -> s.hold(3)).isInstanceOf(InsufficientStock.class);
        s.hold(2);                                       // exactly to zero available
        assertThat(s.available()).isZero();
    }

    @Test
    void releaseReturnsHeldUnitsToAvailable() {
        StockItem s = item(10);
        s.hold(4);
        s.release(4);
        assertThat(s.available()).isEqualTo(10);
        assertThat(s.reserved()).isZero();
    }

    @Test
    void commitRemovesUnitsFromOnHandAndReserved() {
        StockItem s = item(10);
        s.hold(4);
        s.commit(4);
        assertThat(s.quantity()).isEqualTo(6);           // on-hand left
        assertThat(s.reserved()).isZero();
        assertThat(s.available()).isEqualTo(6);
    }

    @Test
    void lowStockReflectsReorderThreshold() {
        StockItem s = item(5);
        s.configure("MAIN", 5);
        assertThat(s.lowStock()).isTrue();               // available 5 <= threshold 5
        s.setOnHand(20);
        assertThat(s.lowStock()).isFalse();
    }

    @Test
    void rejectsNonPositiveHold() {
        assertThatThrownBy(() -> item(5).hold(0)).isInstanceOf(IllegalArgumentException.class);
    }
}
