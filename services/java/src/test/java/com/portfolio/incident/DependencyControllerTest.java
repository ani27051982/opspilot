// Author: Animesh Kumar Dubey
package com.portfolio.incident;

import org.junit.jupiter.api.Test;
import org.springframework.data.redis.connection.RedisConnection;
import org.springframework.data.redis.connection.RedisConnectionFactory;
import org.springframework.jdbc.core.JdbcTemplate;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class DependencyControllerTest {
    @Test
    void reportsDatabaseAndCacheConnectivity() {
        JdbcTemplate jdbc = mock(JdbcTemplate.class);
        RedisConnectionFactory redisFactory = mock(RedisConnectionFactory.class);
        RedisConnection redis = mock(RedisConnection.class);
        when(jdbc.queryForObject("SELECT 1", Integer.class)).thenReturn(1);
        when(redisFactory.getConnection()).thenReturn(redis);

        var result = new DependencyController(jdbc, redisFactory).dependencies();

        assertEquals("connected", result.get("postgres"));
        assertEquals("connected", result.get("redis"));
        verify(redis).ping();
    }
}
