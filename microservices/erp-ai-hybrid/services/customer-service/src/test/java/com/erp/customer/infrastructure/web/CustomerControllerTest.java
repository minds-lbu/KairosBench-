package com.erp.customer.infrastructure.web;

import com.erp.customer.application.CustomerNotFound;
import com.erp.customer.domain.model.*;
import com.erp.customer.infrastructure.CustomerUseCases;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.boot.test.mock.mockito.MockBean;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

/** Web-slice test — HTTP contract + credit-status exception mapping. */
@WebMvcTest(CustomerController.class)
class CustomerControllerTest {

    @Autowired MockMvc mvc;
    @MockBean CustomerUseCases useCases;

    private static Customer gold() {
        Customer c = Customer.register("Ada", "ada@x.io", Tier.GOLD, Money.of("1000.00"));
        c.assignId(1L);
        return c;
    }

    @Test
    void getReturnsCustomerViewWithDiscountRate() throws Exception {
        when(useCases.get(1L)).thenReturn(gold());
        mvc.perform(get("/customers/1"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.tier").value("GOLD"))
                .andExpect(jsonPath("$.discountRate").value(0.10))
                .andExpect(jsonPath("$.availableCredit").value(1000.00));
    }

    @Test
    void insufficientCreditMapsTo402() throws Exception {
        when(useCases.charge(anyLong(), any())).thenThrow(new InsufficientCredit());
        mvc.perform(post("/customers/1/credit/charge").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"amount\":\"9999.00\"}"))
                .andExpect(status().isPaymentRequired());
    }

    @Test
    void suspendedMapsTo409() throws Exception {
        when(useCases.charge(anyLong(), any())).thenThrow(new CustomerSuspended());
        mvc.perform(post("/customers/1/credit/charge").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"amount\":\"10.00\"}"))
                .andExpect(status().isConflict());
    }

    @Test
    void unknownCustomerMapsTo404() throws Exception {
        when(useCases.get(9L)).thenThrow(new CustomerNotFound(9));
        mvc.perform(get("/customers/9")).andExpect(status().isNotFound());
    }
}
