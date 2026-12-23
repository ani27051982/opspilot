// Author: Animesh Kumar Dubey
package com.animesh.opspilot.changes;

import com.animesh.opspilot.changes.ChangeViews.View;
import com.animesh.opspilot.changes.Changes.Wish;
import com.animesh.opspilot.security.Caller;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotNull;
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
import tools.jackson.databind.ObjectMapper;

@RestController
@RequestMapping("/api/v1")
public class ChangeController {
    private final Changes changes;
    private final ChangeStore store;
    private final ChangeRunner runner;
    private final ObjectMapper json;

    public ChangeController(Changes changes, ChangeStore store, ChangeRunner runner, ObjectMapper json) {
        this.changes = changes;
        this.store = store;
        this.runner = runner;
        this.json = json;
    }

    public enum Answer { APPROVE, REJECT }

    public record Decision(@NotNull Answer decision, @Size(max = 1000) String note) {
    }

    /** The answer comes at once; the saga runs on by itself. */
    @PostMapping("/incidents/{incident}/changes")
    @ResponseStatus(HttpStatus.ACCEPTED)
    View request(Caller caller, @PathVariable UUID incident, @Valid @RequestBody Wish wish) {
        Change change = changes.request(caller, incident, wish);
        runner.start(change.id());
        return view(caller, change);
    }

    @GetMapping("/changes")
    List<View> latest(Caller caller, @RequestParam(defaultValue = "false") boolean waiting) {
        return store.latest(caller.tenant(), waiting).stream().map(change -> view(caller, change)).toList();
    }

    @GetMapping("/changes/{id}")
    View one(Caller caller, @PathVariable UUID id) {
        return view(caller, store.of(caller.tenant(), id));
    }

    @PostMapping("/changes/{id}/approvals")
    View decide(Caller caller, @PathVariable UUID id, @Valid @RequestBody Decision decision) {
        changes.decide(caller, id, decision.decision() == Answer.APPROVE, decision.note());
        runner.wakeUp(id);
        return view(caller, store.of(caller.tenant(), id));
    }

    private View view(Caller caller, Change change) {
        return ChangeViews.view(change, store, json, caller.id());
    }
}
