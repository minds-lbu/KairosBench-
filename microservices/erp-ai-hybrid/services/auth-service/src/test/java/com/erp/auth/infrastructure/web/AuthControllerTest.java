package com.erp.auth.infrastructure.web;

import com.erp.auth.application.AuthService.LoginResult;
import com.erp.auth.domain.model.AuthExceptions.BadCredentials;
import com.erp.auth.domain.model.AuthExceptions.UsernameTaken;
import com.erp.auth.infrastructure.AuthUseCases;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.boot.test.mock.mockito.MockBean;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

/** Web-slice test — login/register contract + auth exception mapping. */
@WebMvcTest(AuthController.class)
class AuthControllerTest {

    @Autowired MockMvc mvc;
    @MockBean AuthUseCases useCases;

    @Test
    void loginReturnsBearerToken() throws Exception {
        when(useCases.login(any(), any())).thenReturn(new LoginResult("jwt-123", "Bearer", "ADMIN"));
        mvc.perform(post("/auth/login").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"username\":\"ada\",\"password\":\"pw\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.token").value("jwt-123"))
                .andExpect(jsonPath("$.tokenType").value("Bearer"));
    }

    @Test
    void badCredentialsMapTo401() throws Exception {
        when(useCases.login(any(), any())).thenThrow(new BadCredentials());
        mvc.perform(post("/auth/login").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"username\":\"ada\",\"password\":\"wrong\"}"))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void duplicateRegistrationMapsTo409() throws Exception {
        when(useCases.register(any(), any(), any())).thenThrow(new UsernameTaken("ada"));
        mvc.perform(post("/auth/register").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"username\":\"ada\",\"password\":\"pw\"}"))
                .andExpect(status().isConflict());
    }
}
