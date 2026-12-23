// Author: Animesh Kumar Dubey
package com.animesh.opspilot.incidents;

import java.time.Instant;
import java.util.UUID;

/** Something that is wrong with a service, from its first alert until a person or silence closes it. */
public record Incident(UUID id, long number, String tenant, String service, String title, Severity severity,
        Status status, String rootService, String rootCause, String assignee, Outcome outcome, String note,
        Instant openedAt, Instant quietSince, Instant closedAt, String closedBy, Instant updatedAt) {
    /** The most serious one comes first. */
    public enum Severity { SEV1, SEV2, SEV3, SEV4 }

    public enum Status {
        /** The agents are on it. */
        INVESTIGATING,
        /** They found the cause and propose a change. */
        READY,
        NEEDS_PERSON,
        /** A change is on its way. */
        CHANGING,
        /** A change helped, and the incident closes once the alerts stay quiet. */
        MONITORING,
        CLOSED
    }

    public enum Outcome { FIXED, RECOVERED, FALSE_ALARM, DUPLICATE }

    public String label() {
        return label(number);
    }

    static String label(long number) {
        return "INC-" + number;
    }
}
