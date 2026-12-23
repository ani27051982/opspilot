// Author: Animesh Kumar Dubey
package com.animesh.opspilot.changes;

import java.time.Instant;
import java.util.List;
import java.util.UUID;

/** One change that repairs an incident, from the request until it is checked or undone. */
public record Change(UUID id, long number, String tenant, UUID incidentId, String service, Action action,
        String parameters, Risk risk, String reason, String requester, String requesterId, boolean byAgents,
        Status status, String detail, int approvalsNeeded, String simulation, Instant expiresAt,
        CommandStatus commandStatus, String stateBefore, String stateAfter, String health, Instant requestedAt,
        Instant updatedAt, Instant finishedAt) {
    public enum Action { ROLLBACK, RESTART, SCALE, SET_CONFIG }

    public enum Risk { LOW, MEDIUM, HIGH }

    public enum Status {
        REQUESTED, SIMULATING, WAITING_APPROVAL, APPROVED, RUNNING, CHECKING, UNDOING,
        /** The policy says no. */
        DENIED,
        /** The try in the sandbox did not help, or could not be made. */
        SIMULATION_FAILED,
        REJECTED, EXPIRED,
        /** It ran, and the service is well. */
        VERIFIED,
        /** It ran, the service was not well, and everything is as before. */
        UNDONE,
        /** Something is unclear or could not be undone. */
        NEEDS_PERSON
    }

    /** What is known about the signed command. */
    public enum CommandStatus { NONE, SENT, DONE, REFUSED, UNKNOWN, UNDONE }

    public record Approval(String person, String personId, boolean approved, String note, Instant at) {
    }

    public String label() {
        return "CHG-" + number;
    }

    boolean approvedBy(List<Approval> approvals) {
        return approvals.stream().filter(a -> a.approved() && !a.personId().equals(requesterId)).count() >= approvalsNeeded;
    }
}
