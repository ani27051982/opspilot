// Author: Animesh Kumar Dubey
package com.animesh.opspilot.investigations;

import com.animesh.opspilot.audit.AuditTrail;
import com.animesh.opspilot.config.OpsPilotProperties;
import com.animesh.opspilot.config.Problem;
import com.animesh.opspilot.incidents.Incident;
import com.animesh.opspilot.incidents.Incident.Severity;
import com.animesh.opspilot.incidents.Incident.Status;
import com.animesh.opspilot.incidents.IncidentStore;
import com.animesh.opspilot.incidents.Timeline;
import com.animesh.opspilot.incidents.Timeline.Kind;
import com.animesh.opspilot.outbox.Outbox;
import com.animesh.opspilot.security.Caller;
import java.time.Clock;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

/**
 * Asks the agents about incidents and keeps what they find. An investigation always ends: with an
 * answer, with a failure, or at its deadline, and then a person takes over.
 *
 * <p>The circuit breaker for the agents is a question to the table of investigations, so that every
 * replica gives the same answer: when the last few failed, new incidents go to a person at once.
 */
@Service
public class Investigations {
    private static final Logger LOG = LoggerFactory.getLogger(Investigations.class);
    private static final String AGENTS = "agents";
    private final JdbcClient sql;
    private final IncidentStore incidents;
    private final Timeline timeline;
    private final Outbox outbox;
    private final AuditTrail audit;
    private final ObjectMapper json;
    private final OpsPilotProperties.Agents settings;
    private final Clock clock;

    public Investigations(JdbcClient sql, IncidentStore incidents, Timeline timeline, Outbox outbox, AuditTrail audit,
            ObjectMapper json, OpsPilotProperties settings, Clock clock) {
        this.sql = sql;
        this.incidents = incidents;
        this.timeline = timeline;
        this.outbox = outbox;
        this.audit = audit;
        this.json = json;
        this.settings = settings.agents();
        this.clock = clock;
    }

    /** What the agents get to work with. Everything else they read with their own tools. */
    record Task(UUID runId, About incident) {
    }

    record About(UUID id, String number, String service, String title, Instant openedAt, List<Alarm> alerts) {
    }

    record Alarm(String name, String service, String summary) {
    }

    public record Investigation(UUID runId, UUID incidentId, String tenant, String status, String requestedBy,
            Instant startedAt, Instant deadlineAt, Instant finishedAt, String reason, String result) {
    }

    /** Starts one unless the agents rest, and says so in the timeline. Returns whether it started. */
    @Transactional(propagation = Propagation.MANDATORY)
    public boolean start(Incident incident, String by) {
        Instant now = clock.instant();
        if (!settings.enabled() || resting()) {
            incidents.moveTo(incident.id(), Status.NEEDS_PERSON, now);
            timeline.add(incident.id(), Kind.SYSTEM, AGENTS,
                    settings.enabled() ? "The agents do not answer at the moment, so a person has to look into this"
                            : "The agents are switched off, so a person has to look into this");
            return false;
        }
        UUID run = UUID.randomUUID();
        sql.sql("INSERT INTO investigation (run_id, incident_id, tenant, status, requested_by, started_at, deadline_at) "
                + "VALUES (?, ?, ?, 'RUNNING', ?, ?, ?)").params(run, incident.id(), incident.tenant(), by,
                        Outbox.utc(now), Outbox.utc(now.plus(settings.deadline()))).update();
        List<Alarm> alarms = sql.sql("SELECT name, service, summary FROM alert WHERE incident_id = ? ORDER BY received_at LIMIT 20")
                .param(incident.id()).query(Alarm.class).list();
        outbox.add(Outbox.INCIDENTS, incident.id().toString(), "incident.investigate", incident.tenant(),
                new Task(run, new About(incident.id(), incident.label(), incident.service(), incident.title(),
                        incident.openedAt(), alarms)));
        incidents.moveTo(incident.id(), Status.INVESTIGATING, now);
        return true;
    }

    /** The first alert seldom tells much, so the agents wait until its neighbours are there too. */
    @Transactional(propagation = Propagation.MANDATORY)
    public void opened(Incident incident) {
        if (settings.lookAfter().isZero() || !settings.enabled() || resting()) {
            start(incident, AuditTrail.SYSTEM);
        } else {
            incidents.moveTo(incident.id(), Status.INVESTIGATING, clock.instant());
        }
    }

    /** Sends the agents to every new incident that has waited long enough. Returns how many there were. */
    @Transactional
    public int begin() {
        List<UUID> due = sql.sql("SELECT id FROM incident WHERE status = 'INVESTIGATING' AND opened_at <= ? "
                + "AND NOT EXISTS (SELECT 1 FROM investigation WHERE incident_id = incident.id) ORDER BY opened_at LIMIT 50 "
                + "FOR UPDATE SKIP LOCKED").param(Outbox.utc(clock.instant().minus(settings.lookAfter())))
                .query(UUID.class).list();
        due.forEach(id -> start(incidents.lock(id), AuditTrail.SYSTEM));
        return due.size();
    }

    /** A person asks for another look, for example after new signs came in. */
    @Transactional
    public void again(Caller person, UUID id) {
        Incident incident = incidents.lock(person.tenant(), id);
        if (incident.status() != Status.READY && incident.status() != Status.NEEDS_PERSON) {
            throw Problem.conflict("The agents can only look at an incident that waits for a person");
        }
        if (sql.sql("SELECT count(*) FROM investigation WHERE incident_id = ? AND status = 'RUNNING'").param(id)
                .query(Long.class).single() > 0) {
            throw Problem.conflict("The agents are looking at this incident already");
        }
        if (!start(incident, person.name())) {
            throw new Problem(HttpStatus.SERVICE_UNAVAILABLE,
                    "The agents do not answer at the moment. Try again in a minute.");
        }
        timeline.add(id, Kind.PERSON, person.name(), "Asked the agents to look again");
        audit.add(person.tenant(), person.name(), "incident.investigate", incident.label(), Map.of());
    }

    /**
     * True while the agents get no new work. After the rest, one incident at a time tries them, until
     * one gets an answer.
     */
    public boolean resting() {
        return sql.sql("SELECT coalesce(count(*) = :n AND bool_and(status IN ('FAILED', 'TIMED_OUT')) "
                + "AND (max(finished_at) > :after OR EXISTS (SELECT 1 FROM investigation WHERE status = 'RUNNING')), false) "
                + "FROM (SELECT status, finished_at FROM investigation WHERE status <> 'RUNNING' "
                + "ORDER BY finished_at DESC LIMIT :n) AS latest").param("n", settings.restAfter())
                .param("after", Outbox.utc(clock.instant().minus(settings.restFor()))).query(Boolean.class).single();
    }

    @Transactional
    public void step(UUID run, JsonNode step) {
        sql.sql("INSERT INTO investigation_step (run_id, agent, at, step) SELECT ?, ?, ?, ?::jsonb "
                + "WHERE EXISTS (SELECT 1 FROM investigation WHERE run_id = ?) ON CONFLICT DO NOTHING")
                .params(run, step.path("agent").asString("agent"),
                        Outbox.utc(OffsetDateTime.parse(step.path("at").asString()).toInstant()),
                        json.writeValueAsString(step), run).update();
    }

    /** Puts an answer on its incident. One that comes after the deadline is kept, but decides nothing. */
    @Transactional
    public void finished(UUID run, JsonNode result) {
        String status = result.path("status").asString("");
        if (!status.equals("DONE") && !status.equals("NEEDS_PERSON")) {
            throw Problem.unusable("The result has no status");
        }
        Optional<Investigation> ended = end(run, status, null, json.writeValueAsString(result));
        if (ended.isEmpty()) {
            LOG.info("The answer of the investigation {} came too late", run);
            sql.sql("UPDATE investigation SET result = ?::jsonb WHERE run_id = ? AND result IS NULL")
                    .params(json.writeValueAsString(result), run).update();
            return;
        }
        Incident incident = incidents.lock(ended.get().incidentId());
        if (incident.status() == Status.CLOSED) {
            return;
        }
        String service = result.path("rootService").asString(incident.service());
        String cause = result.path("rootCause").asString("UNKNOWN");
        Severity severity = Severity.valueOf(result.path("severity").asString(incident.severity().name()));
        if (!audit.has(incident.tenant(), "incident.severity", incident.label())) { // what a person said stays
            incidents.severity(incident.id(), severity);
        }
        incidents.cause(incident.id(), service, cause);
        if (incident.status() == Status.INVESTIGATING) { // or somebody asked for a change in the meantime
            incidents.moveTo(incident.id(), status.equals("DONE") ? Status.READY : Status.NEEDS_PERSON, clock.instant());
        }
        double confidence = result.path("confidence").asDouble(0);
        timeline.add(incident.id(), Kind.AGENT, AGENTS, "%s (%.0f%% sure). %s".formatted(
                result.path("rootCauseTitle").asString("No cause was found"), confidence * 100,
                status.equals("DONE") ? "They propose a change" : "A person has to look closer"));
        audit.add(incident.tenant(), AGENTS, "incident.investigated", incident.label(),
                Map.of("run", run, "status", status, "cause", cause, "service", service, "confidence", confidence));
    }

    @Transactional
    public void failed(UUID run, String reason) {
        end(run, "FAILED", reason, null).ifPresent(ended -> toPerson(ended, "The agents could not finish: " + reason));
    }

    /** Ends every investigation whose time is over. Returns how many there were. */
    @Transactional
    public int expire() {
        List<UUID> late = sql.sql("SELECT run_id FROM investigation WHERE status = 'RUNNING' AND deadline_at < ? "
                + "FOR UPDATE SKIP LOCKED").param(Outbox.utc(clock.instant())).query(UUID.class).list();
        late.forEach(run -> end(run, "TIMED_OUT", "No answer in time", null)
                .ifPresent(ended -> toPerson(ended, "The agents gave no answer in time")));
        return late.size();
    }

    private void toPerson(Investigation ended, String why) {
        LOG.warn("Investigation {} ended without an answer: {}", ended.runId(), why);
        Incident incident = incidents.lock(ended.incidentId());
        if (incident.status() == Status.INVESTIGATING) {
            incidents.moveTo(incident.id(), Status.NEEDS_PERSON, clock.instant());
            timeline.add(incident.id(), Kind.AGENT, AGENTS, why);
            audit.add(incident.tenant(), AGENTS, "incident.uninvestigated", incident.label(), Map.of("why", why));
        }
    }

    /** Empty when it has ended before, or never was. */
    private Optional<Investigation> end(UUID run, String status, String reason, String result) {
        return sql.sql("UPDATE investigation SET status = ?, finished_at = ?, reason = left(?, 500), result = ?::jsonb "
                + "WHERE run_id = ? AND status = 'RUNNING' RETURNING *")
                .params(status, Outbox.utc(clock.instant()), reason, result, run).query(Investigation.class).optional();
    }

    public List<Investigation> of(UUID incident) {
        return sql.sql("SELECT * FROM investigation WHERE incident_id = ? ORDER BY started_at DESC").param(incident)
                .query(Investigation.class).list();
    }

    public List<JsonNode> steps(UUID run) {
        return sql.sql("SELECT step FROM investigation_step WHERE run_id = ? ORDER BY at").param(run)
                .query(String.class).list().stream().map(json::readTree).toList();
    }
}
