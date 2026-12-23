// Author: Animesh Kumar Dubey
package com.animesh.opspilot.incidents;

import com.animesh.opspilot.audit.AuditTrail;
import com.animesh.opspilot.config.Problem;
import com.animesh.opspilot.incidents.Incident.Outcome;
import com.animesh.opspilot.incidents.Incident.Severity;
import com.animesh.opspilot.incidents.Incident.Status;
import com.animesh.opspilot.outbox.Outbox;
import java.time.Instant;
import java.util.Collection;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

@Repository
public class IncidentStore {
    private final JdbcClient sql;
    private final AuditTrail audit;

    public IncidentStore(JdbcClient sql, AuditTrail audit) {
        this.sql = sql;
        this.audit = audit;
    }

    public Incident open(String tenant, String service, String title, Severity severity, Instant now) {
        Incident opened = sql.sql("INSERT INTO incident (id, tenant, service, title, severity, status, opened_at, updated_at) "
                + "VALUES (?, ?, ?, ?, ?, 'NEEDS_PERSON', ?, ?) RETURNING *")
                .params(UUID.randomUUID(), tenant, service, title, severity.name(), Outbox.utc(now), Outbox.utc(now))
                .query(Incident.class).single();
        audit.add(tenant, AuditTrail.SYSTEM, "incident.opened", opened.label(),
                Map.of("service", service, "title", title, "severity", severity));
        return opened;
    }

    public Incident get(UUID id) {
        return sql.sql("SELECT * FROM incident WHERE id = ?").param(id).query(Incident.class).single();
    }

    /** Locks the incident until the transaction ends. */
    public Incident lock(UUID id) {
        return sql.sql("SELECT * FROM incident WHERE id = ? FOR UPDATE").param(id).query(Incident.class).single();
    }

    public Incident lock(String tenant, UUID id) {
        return sql.sql("SELECT * FROM incident WHERE id = ? AND tenant = ? FOR UPDATE").params(id, tenant)
                .query(Incident.class).optional().orElseThrow(() -> Problem.notFound("incident"));
    }

    public Incident of(String tenant, UUID id) {
        return sql.sql("SELECT * FROM incident WHERE id = ? AND tenant = ?").params(id, tenant)
                .query(Incident.class).optional().orElseThrow(() -> Problem.notFound("incident"));
    }

    /**
     * The open incident that an alert of {@code service} belongs to: first one about the service itself,
     * then a young one of a service that is connected with it.
     */
    public Optional<Incident> about(String tenant, String service, Collection<String> connected, Instant youngerThan) {
        return sql.sql("""
                SELECT i.* FROM incident i WHERE i.tenant = :tenant AND i.status <> 'CLOSED'
                    AND (i.service = :service OR i.root_service = :service
                        OR EXISTS (SELECT 1 FROM alert a WHERE a.incident_id = i.id AND a.service = :service)
                        OR (i.opened_at > :after AND i.service IN (:connected)))
                ORDER BY i.service = :service DESC, i.root_service IS NOT DISTINCT FROM :service DESC, i.opened_at DESC
                LIMIT 1 FOR UPDATE""").param("tenant", tenant).param("service", service)
                .param("connected", connected).param("after", Outbox.utc(youngerThan)).query(Incident.class).optional();
    }

    public void moveTo(UUID id, Status status, Instant now) {
        sql.sql("UPDATE incident SET status = ?, updated_at = ? WHERE id = ?").params(status.name(), Outbox.utc(now), id)
                .update();
    }

    public void severity(UUID id, Severity severity) {
        sql.sql("UPDATE incident SET severity = ? WHERE id = ?").params(severity.name(), id).update();
    }

    public void cause(UUID id, String rootService, String rootCause) {
        sql.sql("UPDATE incident SET root_service = ?, root_cause = ? WHERE id = ?").params(rootService, rootCause, id)
                .update();
    }

    public void assign(UUID id, String person, Instant now) {
        sql.sql("UPDATE incident SET assignee = ?, updated_at = ? WHERE id = ?").params(person, Outbox.utc(now), id)
                .update();
    }

    /** @param since null when an alert is firing */
    public void quiet(UUID id, Instant since) {
        sql.sql("UPDATE incident SET quiet_since = ? WHERE id = ?")
                .params(since == null ? null : Outbox.utc(since), id).update();
    }

    public void close(UUID id, Outcome outcome, String rootCause, String note, String by, Instant now) {
        sql.sql("UPDATE incident SET status = 'CLOSED', outcome = ?, root_cause = coalesce(?, root_cause), note = ?, "
                + "closed_by = ?, closed_at = ?, updated_at = ? WHERE id = ?")
                .params(outcome.name(), rootCause, note, by, Outbox.utc(now), Outbox.utc(now), id).update();
    }

    public List<UUID> quietBefore(Instant time) {
        return sql.sql("SELECT id FROM incident WHERE quiet_since < ? "
                + "AND status IN ('READY', 'NEEDS_PERSON', 'MONITORING') ORDER BY quiet_since LIMIT 100")
                .param(Outbox.utc(time)).query(UUID.class).list();
    }

    public long count(Status status) {
        return sql.sql("SELECT count(*) FROM incident WHERE status = ?").param(status.name()).query(Long.class).single();
    }
}
