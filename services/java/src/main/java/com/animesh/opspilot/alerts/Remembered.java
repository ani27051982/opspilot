// Author: Animesh Kumar Dubey
package com.animesh.opspilot.alerts;

import java.time.Duration;
import java.util.Optional;
import java.util.UUID;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataAccessException;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;

/**
 * Answers a repeated alert from Redis without asking the database, which is what keeps an alert storm
 * cheap. The tables hold the rule that a repeat opens nothing new, also while Redis is away.
 */
@Component
class Remembered {
    private static final Logger LOG = LoggerFactory.getLogger(Remembered.class);
    private static final Duration FOR = Duration.ofHours(24);
    private final StringRedisTemplate redis;

    Remembered(StringRedisTemplate redis) {
        this.redis = redis;
    }

    /** @param incident null for an alert that ended before anybody heard of it */
    record Seen(UUID incident, String bodyHash) {
    }

    private static String key(String source, String eventKey) {
        return "alert:" + source + ":" + eventKey;
    }

    Optional<Seen> find(String source, String eventKey) {
        try {
            return Optional.ofNullable(redis.opsForValue().get(key(source, eventKey))).map(value -> new Seen(
                    value.length() == 64 ? null : UUID.fromString(value.substring(64)), value.substring(0, 64)));
        } catch (DataAccessException away) {
            LOG.warn("Redis is away, so the database checks for repeats: {}", away.getMessage());
            return Optional.empty();
        }
    }

    void add(String source, String eventKey, UUID incident, String bodyHash) {
        try {
            redis.opsForValue().set(key(source, eventKey), bodyHash + (incident == null ? "" : incident), FOR);
        } catch (DataAccessException away) {
            LOG.warn("Redis did not remember an alert: {}", away.getMessage());
        }
    }
}
