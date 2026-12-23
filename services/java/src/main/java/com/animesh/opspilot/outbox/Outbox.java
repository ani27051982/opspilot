// Author: Animesh Kumar Dubey
package com.animesh.opspilot.outbox;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.List;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.ObjectMapper;

/**
 * Events that wait to be sent to Kafka. They are saved in the transaction of the change they
 * describe, so either both are stored or neither is. {@link OutboxRelay} sends them afterwards.
 */
@Repository
public class Outbox {
    public static final String INCIDENTS = "opspilot.incidents";
    public static final String CHANGES = "opspilot.changes";
    public static final String CATALOG = "opspilot.catalog";
    private static final Duration LONGEST_WAIT = Duration.ofMinutes(1);
    private final JdbcClient sql;
    private final ObjectMapper json;
    private final Clock clock;

    public Outbox(JdbcClient sql, ObjectMapper json, Clock clock) {
        this.sql = sql;
        this.json = json;
        this.clock = clock;
    }

    /** What the receiver gets: a repeat has the same id, so it can be dropped. */
    public record Envelope(UUID eventId, String type, Instant at, String tenant, Object data) {
    }

    public record Waiting(UUID id, String topic, String eventKey, String payload, int attempts) {
    }

    @Transactional(propagation = Propagation.MANDATORY)
    public void add(String topic, String key, String type, String tenant, Object data) {
        Instant now = clock.instant();
        UUID id = UUID.randomUUID();
        sql.sql("INSERT INTO outbox_event (id, topic, event_key, event_type, payload, next_attempt_at, created_at) "
                + "VALUES (?, ?, ?, ?, ?, ?, ?)")
                .params(id, topic, key, type, json.writeValueAsString(new Envelope(id, type, now, tenant, data)),
                        utc(now), utc(now)).update();
    }

    /** Takes due events for this replica only. A claim that ran out belongs to a replica that stopped. */
    @Transactional
    public List<Waiting> claim(int limit, Duration claimFor) {
        Instant now = clock.instant();
        return sql.sql("UPDATE outbox_event SET claimed_until = :until WHERE id IN (SELECT id FROM outbox_event "
                + "WHERE status = 'PENDING' AND next_attempt_at <= :now AND (claimed_until IS NULL OR claimed_until < :now) "
                + "ORDER BY next_attempt_at, created_at LIMIT :limit FOR UPDATE SKIP LOCKED) "
                + "RETURNING id, topic, event_key, payload, attempts")
                .param("until", utc(now.plus(claimFor))).param("now", utc(now)).param("limit", limit)
                .query(Waiting.class).list();
    }

    @Transactional
    public void sent(List<UUID> ids) {
        if (!ids.isEmpty()) {
            sql.sql("UPDATE outbox_event SET status = 'SENT', sent_at = :now, attempts = attempts + 1, "
                    + "claimed_until = NULL, last_error = NULL WHERE id IN (:ids)")
                    .param("now", utc(clock.instant())).param("ids", ids).update();
        }
    }

    /** Waits twice as long after every failure. An event is never given up on. */
    @Transactional
    public void failed(Waiting event, String error) {
        Duration wait = Duration.ofSeconds(1L << Math.min(event.attempts(), 6));
        sql.sql("UPDATE outbox_event SET attempts = attempts + 1, claimed_until = NULL, last_error = left(:error, 500), "
                + "next_attempt_at = :next WHERE id = :id")
                .param("error", error).param("id", event.id())
                .param("next", utc(clock.instant().plus(wait.compareTo(LONGEST_WAIT) > 0 ? LONGEST_WAIT : wait)))
                .update();
    }

    @Transactional
    public int removeSentBefore(Instant before) {
        return sql.sql("DELETE FROM outbox_event WHERE status = 'SENT' AND sent_at < ?").param(utc(before)).update();
    }

    /** Age in seconds of the oldest event that has not been sent. */
    public long oldestWaiting() {
        return sql.sql("SELECT coalesce(extract(epoch FROM :now - min(created_at)), 0)::bigint FROM outbox_event "
                + "WHERE status = 'PENDING'").param("now", utc(clock.instant())).query(Long.class).single();
    }

    /** The JDBC driver takes no {@link Instant}. */
    public static OffsetDateTime utc(Instant instant) {
        return instant.atOffset(ZoneOffset.UTC);
    }
}
