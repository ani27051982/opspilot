// Author: Animesh Kumar Dubey
package com.animesh.opspilot.changes;

import com.animesh.opspilot.changes.Change.Status;
import com.animesh.opspilot.changes.Verdict.Way;
import com.animesh.opspilot.config.OpsPilotProperties;
import dev.dbos.transact.DBOS;
import dev.dbos.transact.workflow.Workflow;
import java.time.Duration;
import java.util.function.Supplier;
import org.springframework.stereotype.Service;

/**
 * The saga of a change: ask the policy, try it on a copy, wait for people, run it, check it, and take
 * it back when the service is not well afterwards. Each step's result is saved in PostgreSQL, so a
 * restart continues after the last finished step, also in the middle of a wait of three days.
 *
 * <p>The command goes out once. When its answer is lost, it counts as unhealthy and is taken back.
 */
@Service
public class ChangeWorkflow {
    static final String WAKE_UP = "approval";
    private final ChangeSteps steps;
    private final DBOS dbos;
    private final OpsPilotProperties.Changes settings;

    public ChangeWorkflow(ChangeSteps steps, DBOS dbos, OpsPilotProperties settings) {
        this.steps = steps;
        this.dbos = dbos;
        this.settings = settings.changes();
    }

    /** The workflow id is the id of the change. */
    @Workflow(name = "change")
    public String run(String id) {
        Verdict allowed = persistently(() -> steps.askPolicy(id));
        if (!allowed.isGo()) {
            return steps.finish(id, Status.DENIED, allowed.detail());
        }
        Verdict tried = persistently(() -> steps.simulate(id));
        if (!tried.isGo()) {
            return steps.finish(id, Status.SIMULATION_FAILED, tried.detail());
        }
        Verdict people = waitForPeople(id);
        if (!people.isGo()) {
            return steps.finish(id, people.way() == Way.NO ? Status.REJECTED : Status.EXPIRED, people.detail());
        }
        // Days may have passed: the rules and the freeze switch are asked again.
        Verdict still = persistently(() -> steps.askPolicyAgain(id));
        if (!still.isGo()) {
            return steps.finish(id, Status.DENIED, still.detail());
        }
        Verdict ran = steps.command(id);
        if (ran.way() == Way.NO) {
            return steps.finish(id, Status.NEEDS_PERSON, ran.detail());
        }
        Verdict checked = ran.isGo() ? check(id) : ran;
        if (checked.isGo()) {
            return steps.finish(id, Status.VERIFIED, checked.detail());
        }
        Verdict undone = persistently(() -> steps.undo(id, checked.detail()));
        return undone.isGo() ? steps.finish(id, Status.UNDONE, checked.detail() + ". " + undone.detail())
                : steps.finish(id, Status.NEEDS_PERSON, checked.detail() + ". It could not be undone: " + undone.detail());
    }

    /** Tries again only when there was no answer, and only what is safe to repeat. */
    private Verdict persistently(Supplier<Verdict> step) {
        Verdict verdict = step.get();
        for (Duration wait : settings.retries()) {
            if (verdict.way() != Way.AWAY) {
                return verdict;
            }
            dbos.sleep(wait);
            verdict = step.get();
        }
        return verdict;
    }

    private Verdict waitForPeople(String id) {
        steps.waitForPeople(id);
        while (true) {
            Verdict people = steps.people(id);
            if (people != null) {
                return people;
            }
            // A wake-up only makes it faster. What counts is what the table says.
            dbos.recv(WAKE_UP, settings.lookAgain());
        }
    }

    private Verdict check(String id) {
        dbos.sleep(settings.settle());
        int inARow = 0;
        Verdict last = Verdict.away("The health was never checked");
        for (int i = 0; i < settings.checks(); i++) {
            if (i > 0) {
                dbos.sleep(settings.checkEvery());
            }
            last = steps.health(id);
            inARow = last.isGo() ? inARow + 1 : 0;
            if (inARow == settings.healthyInARow()) {
                return last;
            }
        }
        return last.isGo() ? Verdict.no("The service did not stay well for long enough") : last;
    }
}
