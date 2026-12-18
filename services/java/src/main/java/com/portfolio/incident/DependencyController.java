// Author: Animesh Kumar Dubey
package com.portfolio.incident;

import org.springframework.data.redis.connection.RedisConnectionFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;
import java.util.Map;

@RestController
class DependencyController {
    private final JdbcTemplate jdbc;
    private final RedisConnectionFactory redis;
    DependencyController(JdbcTemplate jdbc, RedisConnectionFactory redis) { this.jdbc = jdbc; this.redis = redis; }
    @GetMapping("/api/v1/private/dependencies")
    Map<String, String> dependencies() {
        jdbc.queryForObject("SELECT 1", Integer.class);
        try (var connection = redis.getConnection()) { connection.ping(); }
        return Map.of("postgres", "connected", "redis", "connected");
    }
}
