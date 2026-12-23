// Author: Animesh Kumar Dubey
package com.animesh.opspilot.overview;

import com.animesh.opspilot.audit.AuditArchive;
import com.animesh.opspilot.audit.AuditTrail;
import com.animesh.opspilot.changes.Change;
import com.animesh.opspilot.changes.ChangeStore;
import com.animesh.opspilot.incidents.Incident;
import com.animesh.opspilot.incidents.IncidentStore;
import com.animesh.opspilot.investigations.Investigations;
import com.animesh.opspilot.outbox.Outbox;
import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.Map;
import java.util.concurrent.atomic.AtomicLong;
import java.util.function.LongSupplier;
import java.util.stream.Collectors;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataAccessException;
import org.springframework.stereotype.Component;
import org.springframework.transaction.TransactionException;

/** The numbers that the alerts watch. */
@Component
public class Gauges {
    private static final Logger LOG = LoggerFactory.getLogger(Gauges.class);

    private record Reading(String description, LongSupplier read) {
    }

    private final Map<String, Reading> readings;
    private final Map<String, AtomicLong> values;

    public Gauges(IncidentStore incidents, ChangeStore changes, Investigations investigations, Outbox outbox,
            AuditTrail audit, AuditArchive archive, MeterRegistry meters, Clock clock) {
        this.readings = Map.of(
                "opspilot.audit.unarchived.seconds", new Reading("Age of the oldest audit entry in no locked file yet",
                        archive::oldestWaiting),
                "opspilot.incidents.need.person", new Reading("Incidents that the agents could not explain",
                        () -> incidents.count(Incident.Status.NEEDS_PERSON)),
                "opspilot.incidents.ready", new Reading("Incidents with advice that nobody has used yet",
                        () -> incidents.count(Incident.Status.READY)),
                "opspilot.changes.waiting", new Reading("Changes that wait for an approval",
                        () -> changes.count(Change.Status.WAITING_APPROVAL)),
                "opspilot.agents.resting", new Reading("1 while the agents get no new incidents, because they do not answer",
                        () -> investigations.resting() ? 1 : 0),
                "opspilot.outbox.oldest.seconds", new Reading("Age of the oldest event that has not been sent",
                        outbox::oldestWaiting),
                "opspilot.audit.broken", new Reading("Companies whose audit trail does not fit together",
                        auditCheck(audit, clock)));
        this.values = readings.keySet().stream().collect(Collectors.toMap(name -> name, name -> new AtomicLong()));
        readings.forEach((name, reading) -> Gauge.builder(name, values.get(name), AtomicLong::get)
                .description(reading.description()).register(meters));
    }

    /** Reading a whole trail takes a while, so it is done once an hour. */
    private static LongSupplier auditCheck(AuditTrail audit, Clock clock) {
        AtomicLong broken = new AtomicLong();
        Instant[] next = {Instant.EPOCH};
        return () -> {
            if (!clock.instant().isBefore(next[0])) {
                broken.set(audit.tenants().stream().filter(tenant -> !audit.check(tenant).intact()).count());
                next[0] = clock.instant().plus(Duration.ofHours(1));
            }
            return broken.get();
        };
    }

    public void refresh() {
        try {
            readings.forEach((name, reading) -> values.get(name).set(reading.read().getAsLong()));
        } catch (DataAccessException | TransactionException away) {
            LOG.warn("The numbers for the alerts are old, because the database is away: {}", away.getMessage());
        }
    }
}
