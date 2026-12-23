// Author: Animesh Kumar Dubey
package com.animesh.opspilot.changes;

import com.animesh.opspilot.config.OpsPilotProperties;
import dev.dbos.transact.DBOS;
import dev.dbos.transact.StartWorkflowOptions;
import dev.dbos.transact.workflow.WorkflowState;
import dev.dbos.transact.workflow.WorkflowStatus;
import java.time.Clock;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

/**
 * Starts the sagas of changes, wakes them up when somebody decided, and picks up what was left behind:
 * by a replica that never came back, or between saving a request and starting its saga.
 */
@Component
public class ChangeRunner {
    private static final Logger LOG = LoggerFactory.getLogger(ChangeRunner.class);
    private final DBOS dbos;
    private final ChangeWorkflow workflow;
    private final ChangeStore changes;
    private final OpsPilotProperties.Changes settings;
    private final Clock clock;

    public ChangeRunner(DBOS dbos, ChangeWorkflow workflow, ChangeStore changes, OpsPilotProperties settings, Clock clock) {
        this.dbos = dbos;
        this.workflow = workflow;
        this.changes = changes;
        this.settings = settings.changes();
        this.clock = clock;
    }

    /** Starting it twice changes nothing, because the id of the change is its id. */
    public void start(UUID change) {
        String id = change.toString();
        dbos.startWorkflow(() -> workflow.run(id), new StartWorkflowOptions(id));
    }

    public void wakeUp(UUID change) {
        try {
            dbos.send(change.toString(), "decided", ChangeWorkflow.WAKE_UP);
        } catch (RuntimeException lost) {
            LOG.warn("Change {} looks for its approval itself later: {}", change, lost.getMessage());
        }
    }

    public int sweep() {
        List<UUID> left = changes.leftBehind(clock.instant().minus(settings.staleAfter()));
        left.forEach(this::pickUp);
        return left.size();
    }

    private void pickUp(UUID change) {
        String id = change.toString();
        Optional<WorkflowState> state = dbos.getWorkflowStatus(id).map(WorkflowStatus::status);
        LOG.warn("Picking up change {}, whose saga is {}", id, state.map(Enum::name).orElse("missing"));
        if (state.isEmpty()) {
            start(change);
        } else if (state.get().isTerminal()) {
            // It broke for good. Every step looks at the stored data first, so it can start afresh.
            dbos.deleteWorkflow(id);
            start(change);
        } else {
            dbos.resumeWorkflow(id);
        }
    }
}
