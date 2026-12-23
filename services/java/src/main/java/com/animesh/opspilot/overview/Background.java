// Author: Animesh Kumar Dubey
package com.animesh.opspilot.overview;

import com.animesh.opspilot.alerts.Alerts;
import com.animesh.opspilot.audit.AuditArchive;
import com.animesh.opspilot.changes.ChangeRunner;
import com.animesh.opspilot.incidents.Incidents;
import com.animesh.opspilot.investigations.Investigations;
import com.animesh.opspilot.outbox.OutboxRelay;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/** Everything that runs by the clock. Off in tests, which call the work directly. */
@Component
@ConditionalOnProperty(name = "opspilot.background", havingValue = "true", matchIfMissing = true)
public class Background {
    private final OutboxRelay outbox;
    private final Investigations investigations;
    private final Alerts alerts;
    private final Incidents incidents;
    private final ChangeRunner changes;
    private final AuditArchive archive;
    private final Gauges gauges;

    public Background(OutboxRelay outbox, Investigations investigations, Alerts alerts, Incidents incidents,
            ChangeRunner changes, AuditArchive archive, Gauges gauges) {
        this.outbox = outbox;
        this.investigations = investigations;
        this.alerts = alerts;
        this.incidents = incidents;
        this.changes = changes;
        this.archive = archive;
        this.gauges = gauges;
    }

    @Scheduled(fixedDelayString = "${opspilot.every.relay:PT0.5S}")
    public void relay() {
        while (outbox.relay() > 0) {
            // keep going until nothing is due
        }
    }

    @Scheduled(fixedDelayString = "${opspilot.every.deadline:PT5S}")
    public void moveInvestigations() {
        investigations.begin();
        investigations.expire();
    }

    @Scheduled(fixedDelayString = "${opspilot.every.quiet:PT10S}")
    public void closeQuietIncidents() {
        alerts.endSilent();
        incidents.closeQuiet();
    }

    @Scheduled(fixedDelayString = "${opspilot.every.sweep:PT1M}", initialDelayString = "${opspilot.every.sweep:PT1M}")
    public void sweep() {
        changes.sweep();
    }

    @Scheduled(fixedDelayString = "${opspilot.every.archive:PT5M}")
    public void archive() {
        archive.archive();
    }

    @Scheduled(fixedDelayString = "${opspilot.every.gauges:PT10S}")
    public void measure() {
        gauges.refresh();
    }

    @Scheduled(fixedDelayString = "${opspilot.every.clean-up:PT1H}")
    public void cleanUp() {
        outbox.cleanUp();
    }
}
