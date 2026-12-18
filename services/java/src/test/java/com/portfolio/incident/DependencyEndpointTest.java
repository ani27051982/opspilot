// Author: Animesh Kumar Dubey
package com.portfolio.incident;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.data.redis.connection.RedisConnection;
import org.springframework.data.redis.connection.lettuce.LettuceConnectionFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.test.context.support.WithMockUser;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;

import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest
@AutoConfigureMockMvc
class DependencyEndpointTest {
    @Autowired MockMvc mvc;
    @MockitoBean JdbcTemplate jdbc;
    @MockitoBean LettuceConnectionFactory redisFactory;

    @Test
    @WithMockUser(roles = "viewer")
    void dependencyEndpointIsServedForAllowedRole() throws Exception {
        RedisConnection redis = mock(RedisConnection.class);
        when(jdbc.queryForObject("SELECT 1", Integer.class)).thenReturn(1);
        when(redisFactory.getConnection()).thenReturn(redis);

        mvc.perform(get("/api/v1/private/dependencies"))
            .andExpect(status().isOk())
            .andExpect(jsonPath("$.postgres").value("connected"))
            .andExpect(jsonPath("$.redis").value("connected"));
        verify(redis).ping();
    }
}
