// Author: Animesh Kumar Dubey
package com.animesh.opspilot.catalog;

import com.animesh.opspilot.catalog.ServiceEntry.Edit;
import com.animesh.opspilot.catalog.ServiceEntry.Registration;
import com.animesh.opspilot.security.Caller;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Pattern;
import java.util.List;
import java.util.Map;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/v1")
public class CatalogController {
    /** Any key that a source makes up for an event. */
    public static final String KEY = "[\\x21-\\x7e]{8,160}";
    private final Catalog catalog;
    private final ServiceChanges changes;

    public CatalogController(Catalog catalog, ServiceChanges changes) {
        this.catalog = catalog;
        this.changes = changes;
    }

    @PostMapping("/service-events")
    @ResponseStatus(HttpStatus.ACCEPTED)
    Map<String, Boolean> register(Caller source, @Valid @RequestBody Registration registration) {
        return Map.of("changed", catalog.register(source, registration));
    }

    @PostMapping("/change-events")
    @ResponseStatus(HttpStatus.ACCEPTED)
    Map<String, Boolean> changed(Caller source, @RequestHeader("Idempotency-Key") @Pattern(regexp = KEY) String key,
            @Valid @RequestBody ServiceChanges.Report report) {
        return Map.of("repeated", !changes.add(source.tenant(), source.name(), key, report));
    }

    @GetMapping("/services")
    List<ServiceEntry> services(Caller caller) {
        return catalog.all(caller.tenant());
    }

    @PutMapping("/services/{name}")
    ServiceEntry edit(Caller caller, @PathVariable String name, @Valid @RequestBody Edit edit) {
        return catalog.edit(caller, name, edit);
    }

    @GetMapping("/service-changes")
    List<ServiceChanges.Seen> recent(Caller caller, @RequestParam(required = false) String service) {
        return changes.latest(caller.tenant(), service);
    }
}
