package com.erp.inventory.infrastructure.web;

import com.erp.inventory.application.InventoryService.ReserveResult;
import com.erp.inventory.application.StockNotFound;
import com.erp.inventory.domain.model.*;
import com.erp.inventory.infrastructure.InventoryUseCases;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.boot.test.mock.mockito.MockBean;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

import java.time.Duration;

import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

/** Web-slice test — HTTP contract + exception mapping, no database. */
@WebMvcTest(StockController.class)
class StockControllerTest {

    @Autowired MockMvc mvc;
    @MockBean InventoryUseCases useCases;

    @Test
    void reserveReturnsReservationEnvelope() throws Exception {
        Reservation r = Reservation.hold(new Sku("SKU-1"), 3, "order-1", Duration.ofMinutes(15));
        r.assignId(7L);
        when(useCases.reserve(eq("SKU-1"), eq(3), any())).thenReturn(new ReserveResult(r, 7));

        mvc.perform(post("/stock/SKU-1/reserve").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"quantity\":3,\"orderId\":\"order-1\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.reservationId").value(7))
                .andExpect(jsonPath("$.remainingAvailable").value(7));
    }

    @Test
    void insufficientStockMapsTo409() throws Exception {
        when(useCases.reserve(any(), anyInt(), any())).thenThrow(new InsufficientStock(2, 5));
        mvc.perform(post("/stock/SKU-1/reserve").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"quantity\":5}"))
                .andExpect(status().isConflict());
    }

    @Test
    void unknownSkuMapsTo404() throws Exception {
        when(useCases.get("NOPE")).thenThrow(new StockNotFound("NOPE"));
        mvc.perform(get("/stock/NOPE")).andExpect(status().isNotFound());
    }
}
