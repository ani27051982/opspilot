// Author: Animesh Kumar Dubey
package com.portfolio.incident;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.security.test.context.support.WithMockUser;
import org.springframework.test.web.servlet.MockMvc;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest
@AutoConfigureMockMvc
class HealthControllerTest {
    @Autowired MockMvc mvc;

    @Test
    void privateEndpointRequiresAuthentication() throws Exception {
        mvc.perform(get("/api/v1/private")).andExpect(status().isUnauthorized());
    }

    @Test
    @WithMockUser
    void privateEndpointReturnsPayloadForAuthenticatedUser() throws Exception {
        mvc.perform(get("/api/v1/private"))
            .andExpect(status().isOk())
            .andExpect(jsonPath("$.access").value("authenticated"));
    }

    @Test
    @WithMockUser(roles = "admin")
    void dependencyEndpointRejectsAuthenticatedUserWithoutAllowedRole() throws Exception {
        mvc.perform(get("/api/v1/private/dependencies"))
            .andExpect(status().isForbidden());
    }

    @Test
    void healthIsAvailable() throws Exception {
        mvc.perform(get("/api/v1/health"))
            .andExpect(status().isOk())
            .andExpect(jsonPath("$.status").value("ok"));
    }
}
