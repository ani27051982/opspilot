// Author: Animesh Kumar Dubey
package com.animesh.opspilot.incidents;

import com.animesh.opspilot.incidents.Incident.Outcome;
import com.animesh.opspilot.incidents.Incident.Severity;
import com.animesh.opspilot.incidents.Incident.Status;
import com.animesh.opspilot.incidents.IncidentViews.Detail;
import com.animesh.opspilot.incidents.IncidentViews.Page;
import com.animesh.opspilot.investigations.Investigations;
import com.animesh.opspilot.security.Caller;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import java.util.List;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/v1/incidents")
public class IncidentController {
    private final IncidentViews views;
    private final Incidents incidents;
    private final Investigations investigations;

    public IncidentController(IncidentViews views, Incidents incidents, Investigations investigations) {
        this.views = views;
        this.incidents = incidents;
        this.investigations = investigations;
    }

    public record Note(@NotBlank @Size(max = 2000) String text) {
    }

    public record NewSeverity(@NotNull Severity severity) {
    }

    public record Closing(@NotNull Outcome outcome,
            @Pattern(regexp = "BAD_DEPLOY|BAD_CONFIG|MEMORY_LEAK|TRAFFIC_SPIKE|CONSUMER_LAG|DEPENDENCY_DOWN|UNKNOWN")
            String rootCause, @NotBlank @Size(min = 10, max = 2000) String note) {
    }

    @GetMapping
    Page list(Caller caller, @RequestParam(defaultValue = "INVESTIGATING,READY,NEEDS_PERSON,CHANGING,MONITORING")
            List<Status> status, @RequestParam(required = false) String service,
            @RequestParam(defaultValue = "0") @Min(0) @Max(10_000) int page) {
        return views.page(caller.tenant(), status, service, page);
    }

    @GetMapping("/{id}")
    Detail detail(Caller caller, @PathVariable UUID id) {
        return views.detail(caller.tenant(), caller.id(), id);
    }

    @PostMapping("/{id}/investigations")
    @ResponseStatus(HttpStatus.ACCEPTED)
    void investigate(Caller caller, @PathVariable UUID id) {
        investigations.again(caller, id);
    }

    @PostMapping("/{id}/notes")
    @ResponseStatus(HttpStatus.CREATED)
    void note(Caller caller, @PathVariable UUID id, @Valid @RequestBody Note note) {
        incidents.note(caller, id, note.text());
    }

    /** Whoever asks for it works on the incident from now on. */
    @PostMapping("/{id}/assignment")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    void take(Caller caller, @PathVariable UUID id) {
        incidents.take(caller, id);
    }

    @PostMapping("/{id}/severity")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    void severity(Caller caller, @PathVariable UUID id, @Valid @RequestBody NewSeverity wish) {
        incidents.severity(caller, id, wish.severity());
    }

    @PostMapping("/{id}/closing")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    void close(Caller caller, @PathVariable UUID id, @Valid @RequestBody Closing closing) {
        incidents.close(caller, id, closing.outcome(), closing.rootCause(), closing.note());
    }
}
