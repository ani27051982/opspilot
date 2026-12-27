// Author: Animesh Kumar Dubey
package com.animesh.opspilot.changes;

import com.animesh.opspilot.audit.AuditTrail;
import com.animesh.opspilot.catalog.Catalog;
import com.animesh.opspilot.catalog.ServiceChanges;
import com.animesh.opspilot.changes.Boundary.Permit;
import com.animesh.opspilot.changes.Change.Approval;
import com.animesh.opspilot.changes.Change.CommandStatus;
import com.animesh.opspilot.changes.Change.Status;
import com.animesh.opspilot.config.Guards.NotCalledException;
import com.animesh.opspilot.incidents.Incident;
import com.animesh.opspilot.incidents.IncidentStore;
import com.animesh.opspilot.incidents.Timeline;
import com.animesh.opspilot.incidents.Timeline.Kind;
import com.animesh.opspilot.outbox.Outbox;
import com.animesh.opspilot.policy.Freeze;
import com.animesh.opspilot.policy.Policy;
import com.animesh.opspilot.sandbox.Sandbox;
import dev.dbos.transact.workflow.Step;
import io.micrometer.core.instrument.MeterRegistry;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.stream.Collectors;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.client.HttpClientErrorException;
import org.springframework.web.client.RestClientException;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

/**
 * The steps of a change. A step can run again when the service stops before its result was saved, so
 * each one is safe to repeat; the command looks at what is stored first. Calls to other services happen
 * outside transactions. A failing database makes a step wait and try again.
 *
 * <p>A saga that broke for good starts afresh. When its command was sent before that, the steps in front of
 * the command have nothing to decide any more, and the command itself says that its result is unknown.
 */
@Component
public class ChangeSteps {
    private static final Logger LOG = LoggerFactory.getLogger(ChangeSteps.class);
    private static final int TRIES = 8;
    private static final Verdict ALREADY_SENT = Verdict.go("The command was sent before");
    private final ChangeStore changes;
    private final Boundary boundary;
    private final Policy policy;
    private final Freeze freeze;
    private final Sandbox sandbox;
    private final Catalog catalog;
    private final ServiceChanges history;
    private final IncidentStore incidents;
    private final Timeline timeline;
    private final AuditTrail audit;
    private final Outbox outbox;
    private final TransactionTemplate transaction;
    private final ObjectMapper json;
    private final MeterRegistry meters;
    private final Clock clock;

    public ChangeSteps(ChangeStore changes, Boundary boundary, Policy policy, Freeze freeze, Sandbox sandbox,
            Catalog catalog, ServiceChanges history, IncidentStore incidents, Timeline timeline, AuditTrail audit,
            Outbox outbox, TransactionTemplate transaction, ObjectMapper json, MeterRegistry meters, Clock clock) {
        this.changes = changes;
        this.boundary = boundary;
        this.policy = policy;
        this.freeze = freeze;
        this.sandbox = sandbox;
        this.catalog = catalog;
        this.history = history;
        this.incidents = incidents;
        this.timeline = timeline;
        this.audit = audit;
        this.outbox = outbox;
        this.transaction = transaction;
        this.json = json;
        this.meters = meters;
        // From the start, or the first one of its kind would be no increase, and no alert.
        List.of(Status.VERIFIED, Status.UNDONE, Status.NEEDS_PERSON)
                .forEach(status -> meters.counter("opspilot.changes.finished", "status", status.name()));
        this.clock = clock;
    }

    /** What the reports and later investigations learn. */
    public record Finished(String number, String service, Change.Action action, Status status, boolean proposedByAgents) {
    }

    private static boolean sent(Change change) {
        return change.commandStatus() != CommandStatus.NONE;
    }

    @Step(name = "policy", maxAttempts = TRIES)
    public Verdict askPolicy(String id) {
        return decide(id);
    }

    @Step(name = "policy-again", maxAttempts = TRIES)
    public Verdict askPolicyAgain(String id) {
        return decide(id);
    }

    private Verdict decide(String id) {
        Change change = changes.get(UUID.fromString(id));
        if (sent(change)) {
            return ALREADY_SENT;
        }
        Incident incident = incidents.get(change.incidentId());
        try {
            @SuppressWarnings("unchecked")
            Map<String, Object> parameters = json.readValue(change.parameters(), Map.class);
            Policy.Answer answer = policy.ask(new Policy.Question(change.tenant(), change.service(),
                    catalog.get(change.tenant(), change.service()).tier(), change.action().name(), parameters,
                    change.risk().name(), incident.severity().name(), freeze.of(change.tenant()).frozen(),
                    changes.finishedSince(change.tenant(), change.service(), clock.instant().minus(Duration.ofHours(1)))));
            if (!answer.allow()) {
                return Verdict.no("The policy says no: " + String.join("; ", answer.reasons()));
            }
            changes.approvalsNeeded(change.id(), answer.approvals());
            return Verdict.go("The policy allows it with " + answer.approvals() + " approval(s)");
        } catch (NotCalledException | RestClientException away) {
            LOG.warn("The policy did not decide about {}: {}", change.label(), away.getMessage());
            return Verdict.away("The policy does not answer, and without it nothing is changed");
        }
    }

    /** Tries it on a copy. A change that does not help there never gets to the people. */
    @Step(name = "simulate", maxAttempts = TRIES)
    public Verdict simulate(String id) {
        Change change = changes.get(UUID.fromString(id));
        if (sent(change)) {
            return ALREADY_SENT;
        }
        changes.moveTo(change.id(), Status.SIMULATING, clock.instant());
        try {
            JsonNode seen = sandbox.simulate(change);
            changes.simulated(change.id(), json.writeValueAsString(seen));
            if (seen.path("helps").asBoolean(false)) {
                return Verdict.go("The simulation shows that it helps");
            }
            String warnings = seen.path("warnings").valueStream().map(JsonNode::asString).collect(Collectors.joining("; "));
            return Verdict.no("The simulation shows that it does not help" + (warnings.isEmpty() ? "" : ": " + warnings));
        } catch (HttpClientErrorException refused) {
            return Verdict.no("The sandbox refused to try it: " + reason(refused));
        } catch (NotCalledException | RestClientException away) {
            LOG.warn("The simulation of {} got no answer: {}", change.label(), away.getMessage());
            return Verdict.away("The sandbox does not answer");
        }
    }

    private static String reason(HttpClientErrorException refused) {
        JsonNode body = refused.getResponseBodyAs(JsonNode.class);
        return body == null ? refused.getStatusText() : body.path("detail").asString(refused.getStatusText());
    }

    @Step(name = "wait", maxAttempts = TRIES)
    public void waitForPeople(String id) {
        Change change = changes.get(UUID.fromString(id));
        if (change.status() == Status.SIMULATING) {
            transaction.executeWithoutResult(tx -> {
                changes.moveTo(change.id(), Status.WAITING_APPROVAL, clock.instant());
                timeline.add(change.incidentId(), Kind.CHANGE, AuditTrail.SYSTEM, change.label()
                        + " helps in the simulation and waits for " + change.approvalsNeeded() + " approval(s)");
            });
        }
    }

    /** Null while people have not decided. */
    @Step(name = "people", maxAttempts = TRIES)
    public Verdict people(String id) {
        return transaction.execute(tx -> {
            Change change = changes.lock(UUID.fromString(id));
            if (sent(change)) {
                return ALREADY_SENT;
            }
            List<Approval> approvals = changes.approvals(change.id());
            for (Approval one : approvals) {
                if (!one.approved()) {
                    return Verdict.no("Rejected by " + one.person() + (one.note() == null ? "" : ": " + one.note()));
                }
            }
            if (!clock.instant().isBefore(change.expiresAt())) {
                return Verdict.away("Nobody decided in time");
            }
            if (change.approvedBy(approvals)) {
                changes.moveTo(change.id(), Status.APPROVED, clock.instant());
                return Verdict.go("Approved by "
                        + approvals.stream().map(Approval::person).collect(Collectors.joining(", ")));
            }
            // Shows the sweep that somebody is on it.
            changes.moveTo(change.id(), Status.WAITING_APPROVAL, clock.instant());
            return null;
        });
    }

    /** Sends the signed command, once. If it may have been sent before, its result is unknown. */
    @Step(name = "command", maxAttempts = TRIES)
    public Verdict command(String id) {
        UUID change = UUID.fromString(id);
        if (sent(changes.get(change))) {
            return Verdict.away("The service stopped while the command was being sent");
        }
        Permit permit;
        try {
            permit = boundary.permit(change);
        } catch (Boundary.NotPermittedException no) {
            return Verdict.no(no.getMessage());
        }
        if (!changes.markSent(change, clock.instant())) {
            return Verdict.away("The service stopped while the command was being sent");
        }
        try {
            Sandbox.Result result = sandbox.run(permit);
            CommandStatus status = "DONE".equals(result.status()) ? CommandStatus.DONE : CommandStatus.REFUSED;
            transaction.executeWithoutResult(tx -> {
                changes.command(change, status, text(result.before()), text(result.after()), clock.instant());
                if (status == CommandStatus.DONE) {
                    remember(permit.change(), result.before(), result.after(), false);
                }
            });
            return status == CommandStatus.DONE ? Verdict.go("Carried out")
                    : Verdict.no("The sandbox refused the command: " + result.detail());
        } catch (NotCalledException | HttpClientErrorException never) {
            changes.command(change, CommandStatus.REFUSED, null, null, clock.instant());
            return Verdict.no("The command was not carried out: " + never.getMessage());
        } catch (RestClientException lost) {
            LOG.warn("The answer to the command of {} was lost: {}", permit.change().label(), lost.getMessage());
            changes.command(change, CommandStatus.UNKNOWN, null, null, clock.instant());
            return Verdict.away("The answer to the command was lost");
        }
    }

    /** What was changed from here stands next to what others changed, so the agents do not blame an old version. */
    private void remember(Change change, JsonNode from, JsonNode to, boolean undone) {
        boolean version = change.action() == Change.Action.ROLLBACK;
        String what = change.label() + (undone ? " was undone" : ": " + change.action().name().toLowerCase().replace('_', ' ')
                + (version ? "" : " " + change.parameters()));
        String by = "OpsPilot for " + change.requester();
        history.add(change.tenant(), "opspilot", change.label() + (undone ? ":undo" : ":run"), new ServiceChanges.Report(
                change.service(), version ? ServiceChanges.Kind.DEPLOY : ServiceChanges.Kind.CONFIG,
                what.substring(0, Math.min(what.length(), 300)), by.substring(0, Math.min(by.length(), 80)),
                version ? to.path("version").asString(null) : null, version ? from.path("version").asString(null) : null,
                clock.instant()));
    }

    private String text(JsonNode state) {
        return state == null ? null : json.writeValueAsString(state);
    }

    @Step(name = "health", maxAttempts = TRIES)
    public Verdict health(String id) {
        Change change = changes.get(UUID.fromString(id));
        changes.moveTo(change.id(), Status.CHECKING, clock.instant());
        try {
            JsonNode seen = sandbox.health(change.service());
            changes.health(change.id(), json.writeValueAsString(seen), clock.instant());
            return seen.path("healthy").asBoolean(false) ? Verdict.go(change.service() + " is well again")
                    : Verdict.no(change.service() + " is not well after the change");
        } catch (NotCalledException | RestClientException away) {
            LOG.warn("The health after {} is unknown: {}", change.label(), away.getMessage());
            return Verdict.away("The health after the change could not be read");
        }
    }

    @Step(name = "undo", maxAttempts = TRIES)
    public Verdict undo(String id, String why) {
        Change change = changes.get(UUID.fromString(id));
        if (change.status() != Status.UNDOING) {
            transaction.executeWithoutResult(tx -> {
                changes.moveTo(change.id(), Status.UNDOING, clock.instant());
                timeline.add(change.incidentId(), Kind.CHANGE, AuditTrail.SYSTEM,
                        change.label() + " is being undone. " + why);
                audit.add(change.tenant(), AuditTrail.SYSTEM, "change.undoing", change.label(), Map.of("why", why));
            });
        }
        try {
            Sandbox.Result result = sandbox.undo(change.id());
            transaction.executeWithoutResult(tx -> {
                changes.command(change.id(), CommandStatus.UNDONE, null, text(result.after()), clock.instant());
                if ("UNDONE".equals(result.status())) { // and not when the command never came
                    JsonNode from = change.stateAfter() == null ? json.missingNode() : json.readTree(change.stateAfter());
                    remember(change, from, result.after(), true);
                }
            });
            return Verdict.go(String.valueOf(result.detail()));
        } catch (NotCalledException | RestClientException away) {
            LOG.warn("{} could not be undone yet: {}", change.label(), away.getMessage());
            return Verdict.away("the sandbox does not answer");
        }
    }

    /** Ends the change with its audit entry and its event, and moves the incident on, in one transaction. */
    @Step(name = "finish", maxAttempts = TRIES)
    public String finish(String id, Status status, String detail) {
        return transaction.execute(tx -> {
            Change change = changes.lock(UUID.fromString(id));
            if (change.finishedAt() != null) {
                return change.status().name();
            }
            Instant now = clock.instant();
            changes.finish(change.id(), status, detail, now);
            Incident incident = incidents.lock(change.incidentId());
            // While a change is on its way, nothing else moves the incident or closes it.
            incidents.moveTo(incident.id(), status == Status.VERIFIED ? Incident.Status.MONITORING
                    : Incident.Status.NEEDS_PERSON, now);
            timeline.add(incident.id(), Kind.CHANGE, AuditTrail.SYSTEM,
                    change.label() + ": " + status.name().toLowerCase().replace('_', ' ') + ". " + detail);
            audit.add(change.tenant(), AuditTrail.SYSTEM, "change.finished", change.label(),
                    Map.of("status", status, "detail", detail, "action", change.action(), "service", change.service()));
            outbox.add(Outbox.INCIDENTS, incident.id().toString(), "change.finished", change.tenant(),
                    new Finished(change.label(), change.service(), change.action(), status, change.byAgents()));
            meters.counter("opspilot.changes.finished", "status", status.name()).increment();
            return status.name();
        });
    }
}
