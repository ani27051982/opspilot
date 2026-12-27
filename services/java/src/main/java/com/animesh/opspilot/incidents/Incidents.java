// Author: Animesh Kumar Dubey
package com.animesh.opspilot.incidents;

import com.animesh.opspilot.alerts.Alerts;
import com.animesh.opspilot.audit.AuditTrail;
import com.animesh.opspilot.changes.Change;
import com.animesh.opspilot.changes.ChangeStore;
import com.animesh.opspilot.config.OpsPilotProperties;
import com.animesh.opspilot.config.Problem;
import com.animesh.opspilot.incidents.Incident.Outcome;
import com.animesh.opspilot.incidents.Incident.Severity;
import com.animesh.opspilot.incidents.Incident.Status;
import com.animesh.opspilot.incidents.Timeline.Kind;
import com.animesh.opspilot.outbox.Outbox;
import com.animesh.opspilot.security.Caller;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;

/** What people do with an incident, and how it ends. */
@Service
public class Incidents {
    private final IncidentStore incidents;
    private final ChangeStore changes;
    private final Alerts alerts;
    private final Timeline timeline;
    private final AuditTrail audit;
    private final Outbox outbox;
    private final TransactionTemplate transaction;
    private final OpsPilotProperties.Alerts settings;
    private final Clock clock;

    public Incidents(IncidentStore incidents, ChangeStore changes, Alerts alerts, Timeline timeline, AuditTrail audit,
            Outbox outbox, TransactionTemplate transaction, OpsPilotProperties settings, Clock clock) {
        this.incidents = incidents;
        this.changes = changes;
        this.alerts = alerts;
        this.timeline = timeline;
        this.audit = audit;
        this.outbox = outbox;
        this.transaction = transaction;
        this.settings = settings.alerts();
        this.clock = clock;
    }

    /** What the reports and later investigations learn. */
    public record Closed(String number, String service, String title, Severity severity, String rootCause,
            Outcome outcome, String fix, String note, long minutesOpen, int alerts) {
    }

    private Incident open(Caller person, UUID id) {
        Incident incident = incidents.lock(person.tenant(), id);
        if (incident.status() == Status.CLOSED) {
            throw Problem.conflict("This incident is closed");
        }
        return incident;
    }

    @Transactional
    public void note(Caller person, UUID id, String text) {
        open(person, id);
        timeline.add(id, Kind.PERSON, person.name(), text);
    }

    @Transactional
    public void take(Caller person, UUID id) {
        Incident incident = open(person, id);
        incidents.assign(id, person.name(), clock.instant());
        timeline.add(id, Kind.PERSON, person.name(), "Took this incident"
                + (incident.assignee() == null ? "" : " over from " + incident.assignee()));
        audit.add(person.tenant(), person.name(), "incident.taken", incident.label(), Map.of());
    }

    @Transactional
    public void severity(Caller person, UUID id, Severity severity) {
        Incident incident = open(person, id);
        incidents.severity(id, severity);
        timeline.add(id, Kind.PERSON, person.name(), "Changed the severity from " + incident.severity() + " to " + severity);
        audit.add(person.tenant(), person.name(), "incident.severity", incident.label(),
                Map.of("from", incident.severity(), "to", severity));
    }

    /** With alerts that still fire, an incident can only be closed as one that never was. */
    @Transactional
    public void close(Caller person, UUID id, Outcome outcome, String rootCause, String note) {
        Incident incident = open(person, id);
        if (changes.active(id)) {
            throw Problem.conflict("A change is on its way. It has to end first");
        }
        boolean nothing = outcome == Outcome.FALSE_ALARM || outcome == Outcome.DUPLICATE;
        if (!nothing && alerts.firing(id) > 0) {
            throw Problem.conflict("An alert is still firing, so this is not over");
        }
        alerts.silence(id);
        end(incident, outcome, rootCause, note, person.name());
    }

    /** Closes incidents that have been quiet for long enough. Returns how many there were. */
    public int closeQuiet() {
        int closed = 0;
        for (UUID id : incidents.quietBefore(clock.instant().minus(settings.closeWhenQuietFor()))) {
            closed += transaction.execute(tx -> {
                Incident incident = incidents.lock(id);
                // An alert or a person may have been faster.
                if (incident.status() == Status.CLOSED || incident.quietSince() == null || changes.active(id)
                        || alerts.firing(id) > 0) {
                    return 0;
                }
                end(incident, changes.repair(id).isPresent() ? Outcome.FIXED : Outcome.RECOVERED, null,
                        "Quiet for " + settings.closeWhenQuietFor().toMinutes() + " minutes", AuditTrail.SYSTEM);
                return 1;
            });
        }
        return closed;
    }

    private void end(Incident incident, Outcome outcome, String rootCause, String note, String by) {
        Instant now = clock.instant();
        incidents.close(incident.id(), outcome, rootCause, note, by, now);
        Incident closed = incidents.get(incident.id());
        Optional<Change> repair = changes.repair(incident.id());
        String fix = repair.map(change -> change.action() + " " + change.service() + " " + change.parameters()).orElse(null);
        timeline.add(incident.id(), by.equals(AuditTrail.SYSTEM) ? Kind.SYSTEM : Kind.PERSON, by,
                "Closed as " + outcome.name().toLowerCase().replace('_', ' ') + ". " + note);
        audit.add(incident.tenant(), by, "incident.closed", incident.label(), Map.of("outcome", outcome, "note", note,
                "rootCause", String.valueOf(closed.rootCause())));
        List<?> all = alerts.of(incident.id());
        outbox.add(Outbox.INCIDENTS, incident.id().toString(), "incident.closed", incident.tenant(),
                new Closed(closed.label(), closed.rootService() == null ? closed.service() : closed.rootService(),
                        closed.title(), closed.severity(), closed.rootCause(), outcome, fix, note,
                        Duration.between(closed.openedAt(), now).toMinutes(), all.size()));
    }
}
