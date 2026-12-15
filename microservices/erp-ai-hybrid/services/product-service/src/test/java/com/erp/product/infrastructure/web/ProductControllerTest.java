package com.erp.product.infrastructure.web;

import com.erp.product.application.ProductNotFound;
import com.erp.product.domain.model.*;
import com.erp.product.infrastructure.CatalogUseCases;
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

/** Web-slice test — quote contract + exception mapping. */
@WebMvcTest(ProductController.class)
class ProductControllerTest {

    @Autowired MockMvc mvc;
    @MockBean CatalogUseCases useCases;

    @Test
    void quoteReturnsDecomposedLinePrice() throws Exception {
        Product p = Product.create("SKU-1", "Widget", "d", "tools", Money.of("100.00"), Rate.of("0.08"), true);
        when(useCases.quote("SKU-1", 10)).thenReturn(p.quote(10));

        mvc.perform(post("/products/SKU-1/quote").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"quantity\":10}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.discountRate").value(0.05))
                .andExpect(jsonPath("$.lineSubtotal").value(950.00))
                .andExpect(jsonPath("$.lineTotal").value(1026.00));
    }

    @Test
    void quoteInactiveMapsTo409() throws Exception {
        when(useCases.quote(any(), anyInt())).thenThrow(new ProductInactive("SKU-1"));
        mvc.perform(post("/products/SKU-1/quote").contentType(MediaType.APPLICATION_JSON).content("{\"quantity\":1}"))
                .andExpect(status().isConflict());
    }

    @Test
    void getUnknownMapsTo404() throws Exception {
        when(useCases.get("NOPE")).thenThrow(new ProductNotFound("NOPE"));
        mvc.perform(get("/products/NOPE")).andExpect(status().isNotFound());
    }
}
