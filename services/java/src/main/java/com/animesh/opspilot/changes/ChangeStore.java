// Author: Animesh Kumar Dubey
package com.animesh.opspilot.changes;

import com.animesh.opspilot.changes.Change.Approval;
import com.animesh.opspilot.changes.Change.CommandStatus;
import com.animesh.opspilot.changes.Change.Status;
import com.animesh.opspilot.config.Problem;
import com.animesh.opspilot.outbox.Outbox;
import com.animesh.opspilot.security.Caller;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

@Repository
public class ChangeStore {
    private final JdbcClient sql;

    public ChangeStore(JdbcClient sql) {
        this.sql = sql;
    }

    /** @throws org.springframework.dao.DuplicateKeyException when a change of this service is on its way */
    Change add(Caller by, UUID incident, String service, Change.Action action, String parameters, Change.Risk risk,
            String reason, boolean byAgents, Instant now, Instant expires) {
        return sql.sql("INSERT INTO change (id, tenant, incident_id, service, action, parameters, risk, reason, requester, "
                + "requester_id, by_agents, status, expires_at, requested_at, updated_at) "
                + "VALUES (?, ?, ?, ?, ?, ?::jsonb, ?, ?, ?, ?, ?, 'REQUESTED', ?, ?, ?) RETURNING *")
                .params(UUID.randomUUID(), by.tenant(), incident, service, action.name(), parameters, risk.name(), reason,
                        by.name(), by.id(), byAgents, Outbox.utc(expires), Outbox.utc(now), Outbox.utc(now))
                .query(Change.class).single();
    }

    public Change get(UUID id) {
        return sql.sql("SELECT * FROM change WHERE id = ?").param(id).query(Change.class).single();
    }

    Change lock(UUID id) {
        return sql.sql("SELECT * FROM change WHERE id = ? FOR UPDATE").param(id).query(Change.class).single();
    }

    Change lock(String tenant, UUID id) {
        return sql.sql("SELECT * FROM change WHERE id = ? AND tenant = ? FOR UPDATE").params(id, tenant)
                .query(Change.class).optional().orElseThrow(() -> Problem.notFound("change"));
    }

    Change of(String tenant, UUID id) {
        return sql.sql("SELECT * FROM change WHERE id = ? AND tenant = ?").params(id, tenant).query(Change.class)
                .optional().orElseThrow(() -> Problem.notFound("change"));
    }

    public List<Change> ofIncident(UUID incident) {
        return sql.sql("SELECT * FROM change WHERE incident_id = ? ORDER BY requested_at DESC").param(incident)
                .query(Change.class).list();
    }

    List<Change> latest(String tenant, boolean waiting) {
        return sql.sql("SELECT * FROM change WHERE tenant = :tenant AND (NOT :waiting OR status = 'WAITING_APPROVAL') "
                + "ORDER BY requested_at DESC LIMIT 100").param("tenant", tenant).param("waiting", waiting)
                .query(Change.class).list();
    }

    void moveTo(UUID id, Status status, Instant now) {
        sql.sql("UPDATE change SET status = ?, updated_at = ? WHERE id = ?").params(status.name(), Outbox.utc(now), id)
                .update();
    }

    void approvalsNeeded(UUID id, int people) {
        sql.sql("UPDATE change SET approvals_needed = ? WHERE id = ?").params(people, id).update();
    }

    void simulated(UUID id, String simulation) {
        sql.sql("UPDATE change SET simulation = ?::jsonb WHERE id = ?").params(simulation, id).update();
    }

    /** True for the one caller that may send the command. */
    boolean markSent(UUID id, Instant now) {
        return sql.sql("UPDATE change SET command_status = 'SENT', status = 'RUNNING', updated_at = ? "
                + "WHERE id = ? AND command_status = 'NONE'").params(Outbox.utc(now), id).update() == 1;
    }

    void command(UUID id, CommandStatus status, String before, String after, Instant now) {
        sql.sql("UPDATE change SET command_status = ?, state_before = coalesce(?::jsonb, state_before), "
                + "state_after = coalesce(?::jsonb, state_after), updated_at = ? WHERE id = ?")
                .params(status.name(), before, after, Outbox.utc(now), id).update();
    }

    void health(UUID id, String health, Instant now) {
        sql.sql("UPDATE change SET health = ?::jsonb, updated_at = ? WHERE id = ?").params(health, Outbox.utc(now), id)
                .update();
    }

    void finish(UUID id, Status status, String detail, Instant now) {
        sql.sql("UPDATE change SET status = ?, detail = left(?, 1000), finished_at = ?, updated_at = ? WHERE id = ?")
                .params(status.name(), detail, Outbox.utc(now), Outbox.utc(now), id).update();
    }

    List<Approval> approvals(UUID change) {
        return sql.sql("SELECT * FROM approval WHERE change_id = ? ORDER BY at").param(change).query(Approval.class).list();
    }

    void approve(Change change, Caller person, boolean approved, String note, Instant now) {
        sql.sql("INSERT INTO approval (change_id, person_id, person, requester_id, approved, note, at) "
                + "VALUES (?, ?, ?, ?, ?, ?, ?)").params(change.id(), person.id(), person.name(), change.requesterId(),
                        approved, note, Outbox.utc(now)).update();
    }

    long finishedSince(String tenant, String service, Instant since) {
        return sql.sql("SELECT count(*) FROM change WHERE tenant = ? AND service = ? AND finished_at > ? "
                + "AND command_status <> 'NONE'").params(tenant, service, Outbox.utc(since)).query(Long.class).single();
    }

    List<UUID> leftBehind(Instant before) {
        return sql.sql("SELECT id FROM change WHERE finished_at IS NULL AND updated_at < ? LIMIT 100")
                .param(Outbox.utc(before)).query(UUID.class).list();
    }

    public boolean active(UUID incident) {
        return sql.sql("SELECT count(*) FROM change WHERE incident_id = ? AND finished_at IS NULL").param(incident)
                .query(Long.class).single() > 0;
    }

    /** The change that repaired an incident, if one did. */
    public java.util.Optional<Change> repair(UUID incident) {
        return sql.sql("SELECT * FROM change WHERE incident_id = ? AND status = 'VERIFIED' ORDER BY finished_at DESC LIMIT 1")
                .param(incident).query(Change.class).optional();
    }

    public long count(Status status) {
        return sql.sql("SELECT count(*) FROM change WHERE status = ?").param(status.name()).query(Long.class).single();
    }
}
