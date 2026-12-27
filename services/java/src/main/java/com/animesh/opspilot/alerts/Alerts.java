// Author: Animesh Kumar Dubey
package com.animesh.opspilot.alerts;

import com.animesh.opspilot.alerts.Alert.Report;
import com.animesh.opspilot.alerts.Alert.Status;
import com.animesh.opspilot.audit.AuditTrail;
import com.animesh.opspilot.catalog.Catalog;
import com.animesh.opspilot.catalog.ServiceEntry;
import com.animesh.opspilot.config.OpsPilotProperties;
import com.animesh.opspilot.config.Problem;
import com.animesh.opspilot.incidents.Incident;
import com.animesh.opspilot.incidents.Incident.Severity;
import com.animesh.opspilot.incidents.IncidentStore;
import com.animesh.opspilot.incidents.Timeline;
import com.animesh.opspilot.incidents.Timeline.Kind;
import com.animesh.opspilot.investigations.Investigations;
import com.animesh.opspilot.outbox.Outbox;
import com.animesh.opspilot.security.Caller;
import io.github.resilience4j.bulkhead.Bulkhead;
import io.github.resilience4j.bulkhead.BulkheadConfig;
import io.github.resilience4j.bulkhead.BulkheadFullException;
import io.github.resilience4j.bulkhead.BulkheadRegistry;
import io.micrometer.core.instrument.MeterRegistry;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;
import tools.jackson.databind.ObjectMapper;

/**
 * Turns alerts into incidents. A storm of repeats joins one incident, and so do the alerts of services
 * that are connected with it, because one fault shows up in many places.
 */
@Service
public class Alerts {
    private static final Duration HEARD_JUST_NOW = Duration.ofSeconds(10);
    /** They wait for each other, so more of them would only take the database connections that people need. */
    private static final BulkheadConfig IN_TURN = BulkheadConfig.custom().maxConcurrentCalls(6)
            .maxWaitDuration(Duration.ofSeconds(3)).build();
    private final JdbcClient sql;
    private final Remembered remembered;
    private final IncidentStore incidents;
    private final Investigations investigations;
    private final Timeline timeline;
    private final Catalog catalog;
    private final TransactionTemplate transaction;
    private final ObjectMapper json;
    private final MeterRegistry meters;
    private final OpsPilotProperties.Alerts settings;
    private final Bulkhead storing;
    private final Clock clock;

    public Alerts(JdbcClient sql, Remembered remembered, IncidentStore incidents, Investigations investigations,
            Timeline timeline, Catalog catalog, TransactionTemplate transaction, ObjectMapper json, MeterRegistry meters,
            OpsPilotProperties settings, BulkheadRegistry bulkheads, Clock clock) {
        this.sql = sql;
        this.remembered = remembered;
        this.incidents = incidents;
        this.investigations = investigations;
        this.timeline = timeline;
        this.catalog = catalog;
        this.transaction = transaction;
        this.json = json;
        this.meters = meters;
        this.settings = settings.alerts();
        this.storing = bulkheads.bulkhead("alert-storage", IN_TURN);
        this.clock = clock;
    }

    /** @param incidentId null for an alert that was over before anybody heard of it */
    public record Taken(UUID incidentId, boolean repeated) {
    }

    /** Taking the same alert twice changes nothing. */
    public Taken take(Caller source, String key, Report report) {
        String hash = AuditTrail.sha256(json.writeValueAsString(report));
        Optional<Remembered.Seen> seen = remembered.find(source.name(), key);
        if (seen.isPresent()) {
            if (!seen.get().bodyHash().equals(hash)) {
                throw Problem.conflict("This Idempotency-Key was used for another alert");
            }
            count("repeated");
            return new Taken(seen.get().incident(), true);
        }
        Taken taken = report.status() == Status.FIRING ? heardJustNow(source, report) : null;
        if (taken == null) {
            taken = storeInTurn(source, report);
        }
        remembered.add(source.name(), key, taken.incidentId(), hash);
        count(taken.repeated() ? "joined" : "new");
        return taken;
    }

    /**
     * In a storm nearly every message repeats what was said seconds ago. Such a one needs no lock and writes
     * nothing. Null when there is something to store.
     */
    private Taken heardJustNow(Caller source, Report report) {
        return sql.sql("SELECT incident_id FROM alert WHERE tenant = ? AND source = ? AND service = ? AND name = ? "
                + "AND status = 'FIRING' AND last_seen > ?").params(source.tenant(), source.name(), report.service(),
                        report.name(), Outbox.utc(clock.instant().minus(HEARD_JUST_NOW)))
                .query(UUID.class).optional().map(incident -> new Taken(incident, true)).orElse(null);
    }

    private Taken storeInTurn(Caller source, Report report) {
        try {
            return storing.executeSupplier(() -> transaction.execute(tx -> store(source, report)));
        } catch (BulkheadFullException full) {
            count("told to repeat");
            throw new Problem(HttpStatus.SERVICE_UNAVAILABLE, "Too many alerts at once. Send it again with the same key.");
        }
    }

    private void count(String how) {
        meters.counter("opspilot.alerts", "result", how).increment();
    }

    private Taken store(Caller source, Report report) {
        // One at a time for each company: two alerts of one fault must not open two incidents.
        sql.sql("SELECT pg_advisory_xact_lock(hashtextextended('alerts:' || ?, 0))").param(source.tenant())
                .query((row, n) -> true).single();
        Instant now = clock.instant();
        Optional<Alert> known = sql.sql("SELECT * FROM alert WHERE tenant = ? AND source = ? AND service = ? AND name = ? "
                + "AND (status = 'FIRING' OR started_at >= ?) ORDER BY status = 'FIRING' DESC, received_at DESC LIMIT 1")
                .params(source.tenant(), source.name(), report.service(), report.name(), Outbox.utc(report.startedAt()))
                .query(Alert.class).optional();
        // One that ended only for want of a word still fires, for example after a pause of the gateway.
        if (known.isPresent() && !(report.status() == Status.FIRING && wentSilent(known.get()))) {
            Alert alert = known.get();
            if (alert.status() == Status.FIRING) {
                repeat(alert, report, now);
            }
            return new Taken(alert.incidentId(), true);
        }
        if (report.status() == Status.RESOLVED) {
            return new Taken(null, false);
        }
        Severity severity = severity(source.tenant(), report);
        Optional<Incident> open = incidents.about(source.tenant(), report.service(),
                catalog.connected(source.tenant(), report.service()), now.minus(settings.groupWithin()));
        Incident incident = open.orElseGet(
                () -> incidents.open(source.tenant(), report.service(), report.name(), severity, now));
        sql.sql("INSERT INTO alert (id, tenant, incident_id, source, service, name, severity, status, summary, value, "
                + "limit_value, started_at, received_at, last_seen) VALUES (?, ?, ?, ?, ?, ?, ?, 'FIRING', ?, ?, ?, ?, ?, ?)")
                .params(UUID.randomUUID(), source.tenant(), incident.id(), source.name(), report.service(), report.name(),
                        report.severity().name(), report.summary(), report.value(), report.limit(),
                        Outbox.utc(report.startedAt()), Outbox.utc(now), Outbox.utc(now)).update();
        timeline.add(incident.id(), Kind.ALERT, source.name(),
                report.service() + ": " + report.name() + ". " + report.summary());
        if (open.isEmpty()) {
            investigations.opened(incident);
        } else {
            incidents.quiet(incident.id(), null);
            if (severity.compareTo(incident.severity()) < 0) {
                incidents.severity(incident.id(), severity);
            }
        }
        return new Taken(incident.id(), open.isPresent());
    }

    /** Neither its source nor a person ended it: nothing was heard of it for so long that it counted as over. */
    private boolean wentSilent(Alert alert) {
        return alert.status() == Status.RESOLVED
                && alert.lastSeen().isBefore(alert.resolvedAt().minus(settings.overAfter()));
    }

    private void repeat(Alert alert, Report report, Instant now) {
        boolean over = report.status() == Status.RESOLVED;
        sql.sql("UPDATE alert SET last_seen = :now, value = :value, summary = :summary, status = :status, "
                + "resolved_at = :resolved WHERE id = :id").param("now", Outbox.utc(now)).param("value", report.value())
                .param("summary", over ? alert.summary() : report.summary()).param("status", report.status().name())
                .param("resolved", over ? Outbox.utc(now) : null).param("id", alert.id()).update();
        if (over) {
            isOver(alert, " is over", now);
        }
    }

    private void isOver(Alert alert, String how, Instant now) {
        timeline.add(alert.incidentId(), Kind.ALERT, alert.source(), alert.service() + ": " + alert.name() + how);
        if (firing(alert.incidentId()) == 0) {
            incidents.quiet(alert.incidentId(), now);
        }
    }

    /**
     * Ends alerts that their source no longer repeats, for example because it was restarted and knows nothing
     * of them. Without this their incidents would stay open for ever. Returns how many there were.
     */
    public int endSilent() {
        return transaction.execute(tx -> {
            Instant now = clock.instant();
            List<Alert> silent = sql.sql("UPDATE alert SET status = 'RESOLVED', resolved_at = ? WHERE id IN (SELECT id FROM "
                    + "alert WHERE status = 'FIRING' AND last_seen < ? LIMIT 200 FOR UPDATE SKIP LOCKED) RETURNING *")
                    .params(Outbox.utc(now), Outbox.utc(now.minus(settings.overAfter()))).query(Alert.class).list();
            silent.forEach(alert -> isOver(alert, " was not repeated for " + settings.overAfter().toMinutes()
                    + " minutes, so it counts as over", now));
            return silent.size();
        });
    }

    /** A first guess, until the agents or a person know better. */
    private Severity severity(String tenant, Report report) {
        int tier = catalog.find(tenant, report.service()).map(ServiceEntry::tier).orElse(3);
        return switch (report.severity()) {
            case CRITICAL -> tier == 1 ? Severity.SEV1 : Severity.SEV2;
            case WARNING -> Severity.SEV3;
            case INFO -> Severity.SEV4;
        };
    }

    public long firing(UUID incident) {
        return sql.sql("SELECT count(*) FROM alert WHERE incident_id = ? AND status = 'FIRING'").param(incident)
                .query(Long.class).single();
    }

    /** A person says that the alerts of this incident mean nothing. They stay silent until they end and start anew. */
    public void silence(UUID incident) {
        sql.sql("UPDATE alert SET status = 'RESOLVED', resolved_at = ? WHERE incident_id = ? AND status = 'FIRING'")
                .params(Outbox.utc(clock.instant()), incident).update();
    }

    public List<Alert> of(UUID incident) {
        return sql.sql("SELECT * FROM alert WHERE incident_id = ? ORDER BY received_at").param(incident)
                .query(Alert.class).list();
    }
}
