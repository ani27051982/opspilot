// Author: Animesh Kumar Dubey
package com.animesh.opspilot.changes;

import com.animesh.opspilot.changes.Change.Approval;
import com.animesh.opspilot.changes.Change.Status;
import java.time.Clock;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.springframework.stereotype.Component;

/**
 * The only way to a command. It looks at the stored facts once more and hands out a permit, and
 * {@link com.animesh.opspilot.sandbox.Sandbox} signs nothing without one.
 */
@Component
public class Boundary {
    private final ChangeStore changes;
    private final Clock clock;

    public Boundary(ChangeStore changes, Clock clock) {
        this.changes = changes;
        this.clock = clock;
    }

    /** Can only be made in this class. */
    public static final class Permit {
        private final Change change;
        private final List<String> people;

        private Permit(Change change, List<String> people) {
            this.change = change;
            this.people = people;
        }

        public Change change() {
            return change;
        }

        public List<String> people() {
            return people;
        }
    }

    public static class NotPermittedException extends RuntimeException {
        NotPermittedException(String why) {
            super(why);
        }
    }

    Permit permit(UUID id) {
        Change change = changes.get(id);
        List<Approval> approvals = changes.approvals(id);
        Instant now = clock.instant();
        if (change.status() != Status.APPROVED) {
            throw new NotPermittedException(change.label() + " is not approved");
        }
        if (approvals.stream().anyMatch(a -> !a.approved()) || !change.approvedBy(approvals)) {
            throw new NotPermittedException(change.label() + " was not approved by enough people");
        }
        if (!now.isBefore(change.expiresAt())) {
            throw new NotPermittedException("The time for " + change.label() + " is over");
        }
        return new Permit(change, approvals.stream().map(Approval::person).toList());
    }
}
