// Author: Animesh Kumar Dubey
package com.animesh.opspilot.incidents;

import com.animesh.opspilot.alerts.Alert;
import com.animesh.opspilot.alerts.Alerts;
import com.animesh.opspilot.changes.ChangeStore;
import com.animesh.opspilot.changes.ChangeViews;
import com.animesh.opspilot.incidents.Incident.Severity;
import com.animesh.opspilot.incidents.Incident.Status;
import com.animesh.opspilot.investigations.Investigations;
import com.animesh.opspilot.investigations.Investigations.Investigation;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

/** Incidents as the console shows them. */
@Component
public class IncidentViews {
    private static final int PAGE = 25;
    private final JdbcClient sql;
    private final IncidentStore incidents;
    private final Alerts alerts;
    private final Investigations investigations;
    private final ChangeStore changes;
    private final Timeline timeline;
    private final ObjectMapper json;

    public IncidentViews(JdbcClient sql, IncidentStore incidents, Alerts alerts, Investigations investigations,
            ChangeStore changes, Timeline timeline, ObjectMapper json) {
        this.sql = sql;
        this.incidents = incidents;
        this.alerts = alerts;
        this.investigations = investigations;
        this.changes = changes;
        this.timeline = timeline;
        this.json = json;
    }

    public record Line(UUID id, String number, String service, String title, Severity severity, Status status,
            String rootService, String rootCause, String assignee, Incident.Outcome outcome, Instant openedAt,
            Instant closedAt, long alerts, long firing) {
    }

    public record Page(List<Line> incidents, long total, int page, int pages) {
    }

    /** @param result what the agents found, as they said it; null without an answer */
    public record Run(UUID runId, String status, String requestedBy, Instant startedAt, Instant finishedAt,
            String reason, List<JsonNode> steps, JsonNode result) {
    }

    public record Detail(Line incident, String note, String closedBy, Instant quietSince, List<Alert> alerts,
            List<Run> investigations, List<ChangeViews.View> changes, List<Timeline.Line> timeline) {
    }

    private static final String LINE = "SELECT i.id, 'INC-' || i.number AS number, i.service, i.title, i.severity, i.status, "
            + "i.root_service, i.root_cause, i.assignee, i.outcome, i.opened_at, i.closed_at, "
            + "(SELECT count(*) FROM alert a WHERE a.incident_id = i.id) AS alerts, "
            + "(SELECT count(*) FROM alert a WHERE a.incident_id = i.id AND a.status = 'FIRING') AS firing FROM incident i ";

    Page page(String tenant, List<Status> status, String service, int page) {
        List<String> names = status.stream().map(Enum::name).toList();
        String where = "WHERE i.tenant = :tenant AND i.status IN (:status) AND (:service::text IS NULL OR i.service = :service) ";
        long total = sql.sql("SELECT count(*) FROM incident i " + where).param("tenant", tenant).param("status", names)
                .param("service", service).query(Long.class).single();
        // The most serious ones first, but closed ones by time only.
        List<Line> lines = sql.sql(LINE + where + "ORDER BY i.status = 'CLOSED', CASE WHEN i.status <> 'CLOSED' "
                + "THEN i.severity END, i.opened_at DESC LIMIT :size OFFSET :from").param("tenant", tenant)
                .param("status", names).param("service", service).param("size", PAGE).param("from", page * PAGE)
                .query(Line.class).list();
        return new Page(lines, total, page, (int) Math.ceilDiv(total, PAGE));
    }

    /** One moment for everything on the page, so that the parts fit together. */
    @Transactional(readOnly = true, isolation = org.springframework.transaction.annotation.Isolation.REPEATABLE_READ)
    public Detail detail(String tenant, String person, UUID id) {
        Incident incident = incidents.of(tenant, id);
        Line line = sql.sql(LINE + "WHERE i.id = ?").param(id).query(Line.class).single();
        return new Detail(line, incident.note(), incident.closedBy(), incident.quietSince(), alerts.of(id),
                investigations.of(id).stream().map(this::run).toList(),
                changes.ofIncident(id).stream().map(change -> ChangeViews.view(change, changes, json, person)).toList(),
                timeline.of(id));
    }

    private Run run(Investigation run) {
        return new Run(run.runId(), run.status(), run.requestedBy(), run.startedAt(), run.finishedAt(), run.reason(),
                investigations.steps(run.runId()), run.result() == null ? null : json.readTree(run.result()));
    }
}
