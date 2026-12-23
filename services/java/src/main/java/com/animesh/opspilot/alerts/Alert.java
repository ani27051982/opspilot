// Author: Animesh Kumar Dubey
package com.animesh.opspilot.alerts;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import java.time.Instant;
import java.util.UUID;

/** One broken limit, from the monitoring or from the anomaly model. */
public record Alert(UUID id, UUID incidentId, String source, String service, String name, Severity severity,
        Status status, String summary, Double value, Double limitValue, Instant startedAt, Instant receivedAt,
        Instant lastSeen, Instant resolvedAt) {
    public enum Severity { CRITICAL, WARNING, INFO }

    public enum Status { FIRING, RESOLVED }

    /** What a source sends. The same alert again carries the same start. */
    public record Report(@NotBlank @Size(max = 80) String service, @NotBlank @Size(max = 80) String name,
            @NotNull Severity severity, @NotNull Status status, @NotBlank @Size(max = 300) String summary,
            Double value, Double limit, @NotNull Instant startedAt) {
    }
}
