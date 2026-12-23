// Author: Animesh Kumar Dubey
package com.animesh.opspilot.catalog;

import com.animesh.opspilot.audit.AuditTrail;
import com.animesh.opspilot.catalog.ServiceEntry.Edit;
import com.animesh.opspilot.catalog.ServiceEntry.Registration;
import com.animesh.opspilot.config.Problem;
import com.animesh.opspilot.outbox.Outbox;
import com.animesh.opspilot.security.Caller;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.Clock;
import java.time.OffsetDateTime;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** The services of each company. The agents get a copy as a graph, by way of the outbox. */
@Service
public class Catalog {
    private static final int MOST_STEPS = 3;
    private final JdbcClient sql;
    private final Outbox outbox;
    private final AuditTrail audit;
    private final Clock clock;

    public Catalog(JdbcClient sql, Outbox outbox, AuditTrail audit, Clock clock) {
        this.sql = sql;
        this.outbox = outbox;
        this.audit = audit;
        this.clock = clock;
    }

    /** What the agents learn. An older revision never overwrites a newer one there. */
    public record Saved(String name, String team, int tier, String language, List<String> dependsOn, long revision) {
    }

    /** Returns false when nothing is new, so that a pipeline may register its service at every start. */
    @Transactional
    public boolean register(Caller source, Registration given) {
        Optional<ServiceEntry> known = locked(source.tenant(), given.name());
        Registration wanted = known.filter(ServiceEntry::edited).map(entry -> new Registration(given.name(),
                entry.team(), entry.tier(), given.language(), entry.dependsOn())).orElse(given);
        if (known.isPresent() && known.get().says(wanted)) {
            return false;
        }
        save(source, wanted, known.map(ServiceEntry::edited).orElse(false));
        return true;
    }

    @Transactional
    public ServiceEntry edit(Caller person, String name, Edit edit) {
        ServiceEntry known = locked(person.tenant(), name).orElseThrow(() -> Problem.notFound("service"));
        save(person, new Registration(name, edit.team(), edit.tier(), known.language(), edit.dependsOn()), true);
        audit.add(person.tenant(), person.name(), "service.edited", name,
                Map.of("team", edit.team(), "tier", edit.tier(), "dependsOn", edit.dependsOn()));
        return get(person.tenant(), name);
    }

    private void save(Caller by, Registration given, boolean edited) {
        long revision = sql.sql("INSERT INTO service (tenant, name, team, tier, language, depends_on, edited, updated_by, "
                + "updated_at) VALUES (:tenant, :name, :team, :tier, :language, :calls, :edited, :by, :now) "
                + "ON CONFLICT (tenant, name) DO UPDATE SET team = excluded.team, tier = excluded.tier, "
                + "language = excluded.language, depends_on = excluded.depends_on, edited = excluded.edited, "
                + "updated_by = excluded.updated_by, updated_at = excluded.updated_at, revision = service.revision + 1 "
                + "RETURNING revision").param("tenant", by.tenant()).param("name", given.name())
                .param("team", given.team()).param("tier", given.tier()).param("language", given.language())
                .param("calls", given.dependsOn().toArray(String[]::new)).param("edited", edited)
                .param("by", by.name()).param("now", Outbox.utc(clock.instant())).query(Long.class).single();
        outbox.add(Outbox.CATALOG, by.tenant() + ":" + given.name(), "service.saved", by.tenant(), new Saved(given.name(),
                given.team(), given.tier(), given.language(), given.dependsOn(), revision));
    }

    private Optional<ServiceEntry> locked(String tenant, String name) {
        return sql.sql("SELECT * FROM service WHERE tenant = ? AND name = ? FOR UPDATE").params(tenant, name)
                .query(Catalog::entry).optional();
    }

    public Optional<ServiceEntry> find(String tenant, String name) {
        return sql.sql("SELECT * FROM service WHERE tenant = ? AND name = ?").params(tenant, name)
                .query(Catalog::entry).optional();
    }

    public ServiceEntry get(String tenant, String name) {
        return find(tenant, name).orElseThrow(() -> Problem.notFound("service"));
    }

    public List<ServiceEntry> all(String tenant) {
        return sql.sql("SELECT * FROM service WHERE tenant = ? ORDER BY tier, name").param(tenant)
                .query(Catalog::entry).list();
    }

    /** The service itself, what it calls and what calls it, up to three steps away. */
    public Set<String> connected(String tenant, String service) {
        List<ServiceEntry> all = all(tenant);
        Set<String> found = new HashSet<>(reach(all, service, true));
        found.addAll(reach(all, service, false));
        return found;
    }

    private static Set<String> reach(List<ServiceEntry> all, String from, boolean down) {
        Set<String> found = new HashSet<>(Set.of(from));
        for (int step = 0; step < MOST_STEPS; step++) {
            Set<String> next = new HashSet<>();
            for (ServiceEntry entry : all) {
                if (down && found.contains(entry.name())) {
                    next.addAll(entry.dependsOn());
                } else if (!down && entry.dependsOn().stream().anyMatch(found::contains)) {
                    next.add(entry.name());
                }
            }
            found.addAll(next);
        }
        return found;
    }

    private static ServiceEntry entry(ResultSet row, int number) throws SQLException {
        return new ServiceEntry(row.getString("name"), row.getString("team"), row.getInt("tier"),
                row.getString("language"), List.of((String[]) row.getArray("depends_on").getArray()),
                row.getLong("revision"), row.getBoolean("edited"), row.getString("updated_by"),
                row.getObject("updated_at", OffsetDateTime.class).toInstant());
    }
}
