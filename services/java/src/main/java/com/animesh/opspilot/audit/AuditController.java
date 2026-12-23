// Author: Animesh Kumar Dubey
package com.animesh.opspilot.audit;

import com.animesh.opspilot.audit.AuditTrail.Check;
import com.animesh.opspilot.audit.AuditTrail.Entry;
import com.animesh.opspilot.security.Caller;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.List;
import org.springframework.http.HttpHeaders;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;
import tools.jackson.databind.ObjectMapper;

/** For auditors: read the trail, check that nobody touched it, and take it away as a file. */
@RestController
@RequestMapping("/api/v1/audit")
public class AuditController {
    private static final int PAGE = 50;
    private final AuditTrail trail;
    private final AuditArchive archive;
    private final ObjectMapper json;

    public AuditController(AuditTrail trail, AuditArchive archive, ObjectMapper json) {
        this.trail = trail;
        this.archive = archive;
        this.json = json;
    }

    @GetMapping
    List<Entry> latest(Caller caller, @RequestParam(required = false) String subject,
            @RequestParam(defaultValue = "9223372036854775807") long before) {
        return trail.latest(caller.tenant(), subject, before, PAGE);
    }

    @GetMapping("/check")
    Check check(Caller caller) {
        return trail.check(caller.tenant());
    }

    @GetMapping("/archive")
    List<AuditArchive.Archived> archived(Caller caller) {
        return archive.files(caller.tenant());
    }

    /** One JSON object per line, oldest first, so a large trail never has to fit in memory. */
    @GetMapping("/export")
    ResponseEntity<StreamingResponseBody> export(Caller caller) {
        StreamingResponseBody body = out -> write(caller.tenant(), out);
        return ResponseEntity.ok().header(HttpHeaders.CONTENT_TYPE, "application/x-ndjson")
                .header(HttpHeaders.CONTENT_DISPOSITION, "attachment; filename=audit-" + caller.tenant() + ".ndjson")
                .body(body);
    }

    private void write(String tenant, OutputStream out) throws IOException {
        List<Entry> page = trail.after(tenant, 0, 1000);
        while (!page.isEmpty()) {
            for (Entry entry : page) {
                out.write((json.writeValueAsString(entry) + "\n").getBytes(StandardCharsets.UTF_8));
            }
            page = trail.after(tenant, page.getLast().seq(), 1000);
        }
    }
}
