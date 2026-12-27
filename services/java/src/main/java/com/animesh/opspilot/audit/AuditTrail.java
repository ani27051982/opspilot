// Author: Animesh Kumar Dubey
package com.animesh.opspilot.audit;

import com.animesh.opspilot.outbox.Outbox;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Clock;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.TreeMap;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.ObjectMapper;

/**
 * Who did what, in the same transaction as the thing itself. Each entry carries a hash over its own
 * content and the entry before it, so a changed or missing entry shows. The database refuses
 * updates and deletes as well.
 */
@Repository
public class AuditTrail {
    public static final String SYSTEM = "system";
    static final String FIRST = "0".repeat(64);
    private final JdbcClient sql;
    private final ObjectMapper json;
    private final Clock clock;

    public AuditTrail(JdbcClient sql, ObjectMapper json, Clock clock) {
        this.sql = sql;
        this.json = json;
        this.clock = clock;
    }

    public record Entry(String tenant, long seq, Instant at, String actor, String action, String subject,
            String details, String previousHash, String hash) {
        String expectedHash() {
            return sha256(String.join("\n", previousHash, tenant, Long.toString(seq), at.toString(), actor, action,
                    subject, details));
        }
    }

    /** @param brokenAt the first entry that does not fit, or null when all of them do */
    public record Check(boolean intact, long entries, Long brokenAt) {
    }

    @Transactional(propagation = Propagation.MANDATORY)
    public void add(String tenant, String actor, String action, String subject, Map<String, ?> details) {
        // One writer per tenant at a time, until this transaction ends: the chain has no forks.
        sql.sql("SELECT pg_advisory_xact_lock(hashtextextended('audit:' || ?, 0))").param(tenant)
                .query((row, n) -> true).single();
        Optional<Entry> last = sql.sql("SELECT * FROM audit_entry WHERE tenant = ? ORDER BY seq DESC LIMIT 1")
                .param(tenant).query(Entry.class).optional();
        // PostgreSQL keeps microseconds; anything finer would change the hash when it is read back.
        Entry entry = new Entry(tenant, last.map(Entry::seq).orElse(0L) + 1, clock.instant().truncatedTo(ChronoUnit.MICROS),
                actor, action, subject, json.writeValueAsString(new TreeMap<>(details)),
                last.map(Entry::hash).orElse(FIRST), null);
        sql.sql("INSERT INTO audit_entry (tenant, seq, at, actor, action, subject, details, previous_hash, hash) "
                + "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)")
                .params(tenant, entry.seq(), Outbox.utc(entry.at()), actor, action, subject, entry.details(),
                        entry.previousHash(), entry.expectedHash()).update();
    }

    public List<Entry> after(String tenant, long seq, int limit) {
        return sql.sql("SELECT * FROM audit_entry WHERE tenant = ? AND seq > ? ORDER BY seq LIMIT ?")
                .params(tenant, seq, limit).query(Entry.class).list();
    }

    /** The newest entries first; {@code subject} limits them to one incident or change. */
    public List<Entry> latest(String tenant, String subject, long before, int limit) {
        return sql.sql("SELECT * FROM audit_entry WHERE tenant = :tenant AND seq < :before "
                + "AND (:subject::text IS NULL OR subject = :subject) ORDER BY seq DESC LIMIT :limit")
                .param("tenant", tenant).param("before", before).param("subject", subject).param("limit", limit)
                .query(Entry.class).list();
    }

    /** True when somebody did this to an incident or change before. */
    public boolean has(String tenant, String action, String subject) {
        return sql.sql("SELECT EXISTS (SELECT 1 FROM audit_entry WHERE tenant = ? AND subject = ? AND action = ?)")
                .params(tenant, subject, action).query(Boolean.class).single();
    }

    public List<String> tenants() {
        return sql.sql("SELECT DISTINCT tenant FROM audit_entry").query(String.class).list();
    }

    /** Reads the whole chain of one tenant and works out every hash again. */
    public Check check(String tenant) {
        long seq = 0;
        String previous = FIRST;
        while (true) {
            List<Entry> page = after(tenant, seq, 1000);
            if (page.isEmpty()) {
                return new Check(true, seq, null);
            }
            for (Entry entry : page) {
                if (entry.seq() != seq + 1 || !entry.previousHash().equals(previous)
                        || !entry.expectedHash().equals(entry.hash())) {
                    return new Check(false, seq, seq + 1);
                }
                seq = entry.seq();
                previous = entry.hash();
            }
        }
    }

    public static String sha256(String text) {
        try {
            return HexFormat.of().formatHex(
                    MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException error) {
            throw new IllegalStateException(error);
        }
    }
}
