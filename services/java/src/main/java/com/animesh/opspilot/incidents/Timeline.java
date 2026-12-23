// Author: Animesh Kumar Dubey
package com.animesh.opspilot.incidents;

import com.animesh.opspilot.outbox.Outbox;
import java.time.Clock;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

/** What happened in an incident, in words for people. The audit trail holds the exact record. */
@Repository
public class Timeline {
    private static final int LONGEST = 2000;
    private final JdbcClient sql;
    private final Clock clock;

    public Timeline(JdbcClient sql, Clock clock) {
        this.sql = sql;
        this.clock = clock;
    }

    public enum Kind { ALERT, AGENT, PERSON, CHANGE, SYSTEM }

    public record Line(Instant at, Kind kind, String actor, String text) {
    }

    public void add(UUID incident, Kind kind, String actor, String text) {
        sql.sql("INSERT INTO timeline (incident_id, at, kind, actor, text) VALUES (?, ?, ?, ?, ?)")
                .params(incident, Outbox.utc(clock.instant()), kind.name(), actor,
                        text.substring(0, Math.min(text.length(), LONGEST))).update();
    }

    public List<Line> of(UUID incident) {
        return sql.sql("SELECT at, kind, actor, text FROM timeline WHERE incident_id = ? ORDER BY id").param(incident)
                .query(Line.class).list();
    }
}
