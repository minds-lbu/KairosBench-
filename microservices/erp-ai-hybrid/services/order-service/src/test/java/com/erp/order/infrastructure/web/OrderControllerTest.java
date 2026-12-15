package com.erp.order.infrastructure.web;

import com.erp.order.application.OrderApplicationService.NlLookupResult;
import com.erp.order.application.OrderApplicationService.PlaceOrderCommand;
import com.erp.order.application.OrderNotFound;
import com.erp.order.domain.model.*;
import com.erp.order.infrastructure.OrderUseCases;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.boot.test.mock.mockito.MockBean;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

import java.util.List;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

/**
 * Web-layer slice test — verifies the HTTP contract (JSON field names, status
 * codes, exception mapping) without a database. The use-case bean is mocked.
 */
@WebMvcTest(OrderController.class)
class OrderControllerTest {

    @Autowired MockMvc mvc;
    @MockBean OrderUseCases useCases;

    private static Order sampleOrder() {
        Order o = Order.place(new CustomerId(1),
                List.of(new LineQuote("SKU-100", 1, Money.of("100.00"), Rate.ZERO, Money.of("100.00"), Rate.of("0.10"))),
                Rate.of("0.10"), new ShippingPolicy(Money.of("50.00"), Money.of("5.00")));
        o.assignId(1L);
        o.confirm();
        return o;
    }

    @Test
    void createReturnsOrderViewJson() throws Exception {
        when(useCases.place(any(PlaceOrderCommand.class))).thenReturn(sampleOrder());
        mvc.perform(post("/orders").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"customerId\":1,\"sku\":\"SKU-100\",\"quantity\":1}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.id").value(1))
                .andExpect(jsonPath("$.status").value("CONFIRMED"))
                .andExpect(jsonPath("$.total").value(99.00))
                .andExpect(jsonPath("$.lines[0].sku").value("SKU-100"))
                .andExpect(jsonPath("$.lines[0].discountRate").value(0));
    }

    @Test
    void unknownOrderMapsTo404() throws Exception {
        when(useCases.get(anyLong())).thenThrow(new OrderNotFound("order not found: 99"));
        mvc.perform(get("/orders/99")).andExpect(status().isNotFound());
    }

    @Test
    void illegalTransitionMapsTo409() throws Exception {
        when(useCases.advance(anyLong())).thenThrow(new IllegalOrderTransition("cannot advance from DELIVERED"));
        mvc.perform(post("/orders/1/advance")).andExpect(status().isConflict());
    }

    @Test
    void nlLookupDegradedShape() throws Exception {
        when(useCases.nlLookup(any())).thenReturn(new NlLookupResult(true, null, "", java.util.Map.of()));
        mvc.perform(post("/orders/nl-lookup").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"query\":\"weather?\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.degraded").value(true))
                .andExpect(jsonPath("$.hint").exists());
    }
}
