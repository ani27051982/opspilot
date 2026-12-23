// Author: Animesh Kumar Dubey
package com.animesh.opspilot.changes;

import com.animesh.opspilot.changes.Change.Action;
import com.animesh.opspilot.changes.Change.Approval;
import com.animesh.opspilot.changes.Change.CommandStatus;
import com.animesh.opspilot.changes.Change.Risk;
import com.animesh.opspilot.changes.Change.Status;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

/** A change as the console shows it. */
public final class ChangeViews {
    private ChangeViews() {
    }

    public record Vote(String person, boolean approved, String note, Instant at) {
    }

    /** @param own true for the person who asked for it, who cannot approve it */
    public record View(UUID id, String number, UUID incidentId, String service, Action action, JsonNode parameters,
            Risk risk, String reason, String requester, boolean own, boolean byAgents, Status status, String detail,
            int approvalsNeeded, List<Vote> approvals, JsonNode simulation, CommandStatus commandStatus, JsonNode stateBefore,
            JsonNode stateAfter, JsonNode health, Instant requestedAt, Instant expiresAt, Instant finishedAt) {
    }

    /** @param person who is looking */
    public static View view(Change change, ChangeStore store, ObjectMapper json, String person) {
        List<Approval> approvals = store.approvals(change.id());
        return new View(change.id(), change.label(), change.incidentId(), change.service(), change.action(),
                json.readTree(change.parameters()), change.risk(), change.reason(), change.requester(),
                change.requesterId().equals(person), change.byAgents(), change.status(), change.detail(),
                change.approvalsNeeded(), approvals.stream().map(a -> new Vote(a.person(), a.approved(), a.note(), a.at()))
                        .toList(), tree(json, change.simulation()), change.commandStatus(), tree(json, change.stateBefore()),
                tree(json, change.stateAfter()), tree(json, change.health()), change.requestedAt(), change.expiresAt(),
                change.finishedAt());
    }

    private static JsonNode tree(ObjectMapper json, String text) {
        return text == null ? null : json.readTree(text);
    }
}
