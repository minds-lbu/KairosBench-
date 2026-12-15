package com.erp.llmgateway.infrastructure.web;

import com.erp.llmgateway.application.AssistService;
import com.erp.llmgateway.application.AssistService.SyncOutcome;
import com.erp.llmgateway.domain.model.AssistRequest;
import com.erp.llmgateway.domain.model.AssistResult;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.boot.test.mock.mockito.MockBean;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

import java.util.Map;
import java.util.Optional;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

/** Web-slice test — sync 200/503 by failure mode, async submit, and poll states. */
@WebMvcTest(AssistController.class)
class AssistControllerTest {

    @Autowired MockMvc mvc;
    @MockBean AssistService assist;

    @Test
    void syncHealthyReturns200WithBody() throws Exception {
        when(assist.assist(any(AssistRequest.class)))
                .thenReturn(new SyncOutcome(new AssistResult(false, Map.of("answer", "hi")), false));
        mvc.perform(post("/v1/assist").contentType(MediaType.APPLICATION_JSON).content("{\"query\":\"hi?\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.answer").value("hi"));
    }

    @Test
    void syncDegradedFailClosedReturns503() throws Exception {
        when(assist.assist(any(AssistRequest.class)))
                .thenReturn(new SyncOutcome(AssistResult.degraded("open"), true));
        mvc.perform(post("/v1/assist").contentType(MediaType.APPLICATION_JSON).content("{\"query\":\"hi?\"}"))
                .andExpect(status().isServiceUnavailable())
                .andExpect(jsonPath("$.degraded").value(true));
    }

    @Test
    void submitReturnsCorrelationId() throws Exception {
        when(assist.submit(any(AssistRequest.class))).thenReturn("req-123");
        mvc.perform(post("/v1/assist/async").contentType(MediaType.APPLICATION_JSON).content("{\"query\":\"hi?\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.requestId").value("req-123"))
                .andExpect(jsonPath("$.status").value("PENDING"));
    }

    @Test
    void submittingASyncOnlyClassIsAClientError() throws Exception {
        when(assist.submit(any(AssistRequest.class)))
                .thenThrow(new IllegalArgumentException("C2/C3 are sync-only"));
        mvc.perform(post("/v1/assist/async").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"query\":\"x\",\"request_class\":\"C2\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.error").value("C2/C3 are sync-only"));
    }

    @Test
    void pollPendingReturns202() throws Exception {
        when(assist.poll("req-1")).thenReturn(Optional.empty());
        mvc.perform(get("/v1/assist/async/req-1")).andExpect(status().isAccepted());
    }

    @Test
    void pollReadyReturns200() throws Exception {
        when(assist.poll("req-1")).thenReturn(Optional.of(new AssistResult(false, Map.of("answer", "done"))));
        mvc.perform(get("/v1/assist/async/req-1"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.answer").value("done"));
    }
}
