// Author: Animesh Kumar Dubey
package com.animesh.opspilot.changes;

import com.animesh.opspilot.audit.AuditTrail;
import com.animesh.opspilot.catalog.Catalog;
import com.animesh.opspilot.changes.Change.Action;
import com.animesh.opspilot.changes.Change.Approval;
import com.animesh.opspilot.changes.Change.Risk;
import com.animesh.opspilot.changes.Change.Status;
import com.animesh.opspilot.config.OpsPilotProperties;
import com.animesh.opspilot.config.Problem;
import com.animesh.opspilot.incidents.Incident;
import com.animesh.opspilot.incidents.IncidentStore;
import com.animesh.opspilot.incidents.Timeline;
import com.animesh.opspilot.incidents.Timeline.Kind;
import com.animesh.opspilot.investigations.Investigations;
import com.animesh.opspilot.security.Caller;
import com.animesh.opspilot.security.SecurityConfiguration;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import java.time.Clock;
import java.time.Instant;
import java.util.EnumSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.UUID;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

/** What people do with changes: ask for one, agree to it or refuse it. {@link ChangeWorkflow} does the rest. */
@Service
public class Changes {
    private static final Set<Incident.Status> WAITING = EnumSet.of(Incident.Status.READY, Incident.Status.NEEDS_PERSON,
            Incident.Status.INVESTIGATING, Incident.Status.MONITORING);
    private final ChangeStore changes;
    private final IncidentStore incidents;
    private final Investigations investigations;
    private final Catalog catalog;
    private final Timeline timeline;
    private final AuditTrail audit;
    private final ObjectMapper json;
    private final OpsPilotProperties.Changes settings;
    private final Clock clock;

    public Changes(ChangeStore changes, IncidentStore incidents, Investigations investigations, Catalog catalog,
            Timeline timeline, AuditTrail audit, ObjectMapper json, OpsPilotProperties settings, Clock clock) {
        this.changes = changes;
        this.incidents = incidents;
        this.investigations = investigations;
        this.catalog = catalog;
        this.timeline = timeline;
        this.audit = audit;
        this.json = json;
        this.settings = settings.changes();
        this.clock = clock;
    }

    /** @param parameters replicas for SCALE; name and value for SET_CONFIG; nothing otherwise */
    public record Wish(@NotNull Action action, @NotBlank @Size(max = 80) String service,
            @NotNull @Size(max = 2) Map<@NotBlank @Size(max = 40) String, @NotNull Object> parameters, @NotNull Risk risk,
            @NotBlank @Size(min = 10, max = 1000) String reason) {
    }

    @Transactional
    public Change request(Caller person, UUID incidentId, Wish wish) {
        Incident incident = incidents.lock(person.tenant(), incidentId);
        if (!WAITING.contains(incident.status())) {
            throw Problem.conflict(incident.status() == Incident.Status.CLOSED ? "This incident is closed"
                    : "A change for this incident is on its way already");
        }
        if (catalog.find(person.tenant(), wish.service()).isEmpty()) {
            throw Problem.unusable("There is no service called " + wish.service() + " in the catalog");
        }
        if (wish.parameters().values().stream().anyMatch(value -> !(value instanceof Number || value instanceof String))) {
            throw Problem.unusable("A parameter has to be a number or a word");
        }
        Instant now = clock.instant();
        JsonNode parameters = json.valueToTree(wish.parameters());
        Change change;
        try {
            change = changes.add(person, incidentId, wish.service(), wish.action(), json.writeValueAsString(parameters),
                    wish.risk(), wish.reason(), proposed(incidentId, wish, parameters), now,
                    now.plus(settings.approveWithin()));
        } catch (DuplicateKeyException busy) {
            throw Problem.conflict("Another change of " + wish.service() + " is on its way");
        }
        incidents.moveTo(incidentId, Incident.Status.CHANGING, now);
        timeline.add(incidentId, Kind.PERSON, person.name(), "Asked for " + change.label() + ": "
                + wish.action().name().toLowerCase().replace('_', ' ') + " " + wish.service() + ". " + wish.reason());
        audit.add(person.tenant(), person.name(), "change.requested", change.label(), Map.of("incident", incident.label(),
                "action", wish.action(), "service", wish.service(), "parameters", wish.parameters(),
                "risk", wish.risk(), "reason", wish.reason(), "byAgents", change.byAgents()));
        return change;
    }

    /** True when it is exactly what the agents advised last. */
    private boolean proposed(UUID incident, Wish wish, JsonNode parameters) {
        return investigations.of(incident).stream().map(run -> run.result()).filter(Objects::nonNull).findFirst()
                .map(result -> json.readTree(result).path("proposal"))
                .filter(advice -> advice.path("action").asString("").equals(wish.action().name())
                        && advice.path("service").asString("").equals(wish.service())
                        && advice.path("risk").asString("").equals(wish.risk().name())
                        && advice.path("parameters").equals(parameters)).isPresent();
    }

    /** Agreeing takes an approver who did not ask for it. The one who asked may take it back. */
    @Transactional
    public Change decide(Caller person, UUID id, boolean approve, String note) {
        Change change = changes.lock(person.tenant(), id);
        boolean own = change.requesterId().equals(person.id());
        if (own && approve) {
            throw Problem.forbidden("Somebody else has to approve your request");
        }
        if (!own && !person.has(SecurityConfiguration.APPROVER)) {
            throw Problem.forbidden("Only an approver can decide about the change of somebody else");
        }
        if (change.status() != Status.WAITING_APPROVAL) {
            throw Problem.conflict(change.label() + " is not waiting for an approval");
        }
        if (!clock.instant().isBefore(change.expiresAt())) {
            throw Problem.conflict("The time for " + change.label() + " is over");
        }
        List<Approval> before = changes.approvals(id);
        if (before.stream().anyMatch(a -> !a.approved() || a.personId().equals(person.id()))) {
            throw Problem.conflict("You have decided already, or somebody rejected it");
        }
        changes.approve(change, person, approve, note, clock.instant());
        timeline.add(change.incidentId(), Kind.PERSON, person.name(), (approve ? "Approved " : "Rejected ")
                + change.label() + (note == null ? "" : ": " + note));
        audit.add(person.tenant(), person.name(), approve ? "change.approved" : "change.rejected", change.label(),
                Map.of("note", String.valueOf(note)));
        return change;
    }
}
