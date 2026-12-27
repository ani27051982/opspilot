// Author: Animesh Kumar Dubey
package com.animesh.opspilot;

import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.animesh.opspilot.changes.Change;
import com.animesh.opspilot.changes.ChangeSteps;
import dev.dbos.transact.DBOS;
import java.time.Duration;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.ResultActions;
import tools.jackson.databind.JsonNode;

/** The saga of a change: every way it can end. */
class ChangeTest extends Platform {
    private static final Map<String, Object> ROLLBACK = Map.of("action", "ROLLBACK", "service", "shop", "parameters", Map.of(),
            "risk", "LOW", "reason", "The errors began with v2");
    @Autowired
    private ChangeSteps steps;
    @Autowired
    private DBOS dbos;

    @DynamicPropertySource
    static void own(DynamicPropertyRegistry registry) {
        database(registry, "changes");
    }

    private UUID trouble() throws Exception {
        service("shop", 1);
        UUID id = fires("shop", "HighErrorRate");
        investigations.finished(run(id), Web.JSON.valueToTree(result("DONE", "shop")));
        return id;
    }

    private ResultActions ask(UUID incident, Map<String, Object> wish) throws Exception {
        return postAs(ravi(), "/api/v1/incidents/" + incident + "/changes", wish);
    }

    private UUID asked(UUID incident) throws Exception {
        return UUID.fromString(json(ask(incident, ROLLBACK).andExpect(status().isAccepted())).get("id").asString());
    }

    private ResultActions decide(String person, String role, UUID change, String decision) throws Exception {
        return postAs(as(person, role), "/api/v1/changes/" + change + "/approvals",
                Map.of("decision", decision, "note", "I looked at the simulation"));
    }

    private JsonNode change(UUID id) throws Exception {
        return read(ravi(), "/api/v1/changes/" + id);
    }

    private String statusOf(UUID change) {
        return sql.sql("SELECT status FROM change WHERE id = ?").param(change).query(String.class).single();
    }

    private JsonNode until(UUID change, String status) throws Exception {
        eventually(() -> statusOf(change).equals(status));
        return change(change);
    }

    private UUID waiting(UUID incident) throws Exception {
        UUID change = asked(incident);
        until(change, "WAITING_APPROVAL");
        return change;
    }

    private UUID approved(UUID incident) throws Exception {
        UUID change = waiting(incident);
        decide("anna", "APPROVER", change, "APPROVE").andExpect(status().isOk());
        return change;
    }

    @Test
    void anApprovedChangeRunsOnceIsCheckedAndTheIncidentCloses() throws Exception {
        UUID incident = trouble();
        UUID id = waiting(incident);
        assertThat(stateOf(incident)).isEqualTo("CHANGING");
        JsonNode seen = change(id);
        assertThat(seen.get("byAgents").asBoolean()).as("it is what the agents advised").isTrue();
        assertThat(seen.get("own").asBoolean()).isTrue();
        assertThat(seen.at("/simulation/helps").asBoolean()).isTrue();
        assertThat(read(anna(), "/api/v1/changes?waiting=true")).hasSize(1);
        assertThat(POLICY.lastQuestion().get("tier").asInt()).isEqualTo(1);
        decide("anna", "APPROVER", id, "APPROVE").andExpect(status().isOk());
        seen = until(id, "VERIFIED");
        assertThat(seen.get("detail").asString()).isEqualTo("shop is well again");
        assertThat(seen.at("/approvals/0/person").asString()).isEqualTo("anna");
        assertThat(seen.at("/stateBefore/version").asString()).isEqualTo("v2");
        assertThat(seen.at("/stateAfter/version").asString()).isEqualTo("v1");
        assertThat(SANDBOX.commandsOf(id)).isEqualTo(1);
        assertThat(SANDBOX.undosOf(id)).isZero();
        assertThat(stateOf(incident)).isEqualTo("MONITORING");
        var history = read(ravi(), "/api/v1/service-changes?service=shop");
        assertThat(history.at("/0/version").asString() + " after " + history.at("/0/previousVersion").asString()).isEqualTo("v1 after v2");
        assertThat(history.at("/0/by").asString()).as("the agents see what was done here").isEqualTo("OpsPilot for ravi");
        ends("shop", "HighErrorRate", clock.instant());
        clock.ahead(Duration.ofMinutes(16));
        assertThat(incidents.closeQuiet()).isEqualTo(1);
        assertThat(incident(incident).at("/incident/outcome").asString()).isEqualTo("FIXED");
        String told = sql.sql("SELECT payload FROM outbox_event WHERE event_type = 'incident.closed' AND event_key = ?")
                .param(incident.toString()).query(String.class).single();
        assertThat(Web.JSON.readTree(told).at("/data/fix").asString()).isEqualTo("ROLLBACK shop {}");
        assertThat(sql.sql("SELECT payload FROM outbox_event WHERE event_type = 'change.finished' AND event_key = ?")
                .param(incident.toString()).query(String.class).single()).contains("\"proposedByAgents\":true");
        assertThat(auditCount("change.finished")).isEqualTo(1);
        var numbers = read(ravi(), "/api/v1/overview");
        assertThat(numbers.get("verified").asInt()).isEqualTo(1);
        assertThat(numbers.get("medianMinutes").asDouble()).isBetween(15.0, 17.0);
        assertThat(numbers.get("hours")).hasSize(24);
        assertThat(numbers.at("/freeze/frozen").asBoolean()).isFalse();
    }

    @Test
    void aChangeThatDoesNotHelpIsUndone() throws Exception {
        UUID incident = trouble();
        SANDBOX.healthy = false;
        UUID id = approved(incident);
        JsonNode seen = until(id, "UNDONE");
        assertThat(seen.get("detail").asString()).isEqualTo("shop is not well after the change. Put back as it was");
        assertThat(SANDBOX.undosOf(id)).isEqualTo(1);
        assertThat(stateOf(incident)).isEqualTo("NEEDS_PERSON");
        var history = read(ravi(), "/api/v1/service-changes?service=shop");
        assertThat(history.at("/0/summary").asString()).endsWith("was undone");
        assertThat(history.at("/0/version").asString()).isEqualTo("v2");
        assertThat(auditCount("change.undoing")).isEqualTo(1);
    }

    @Test
    void theHistoryAlsoHasWhatIsNoRollback() throws Exception {
        UUID incident = trouble();
        Map<String, Object> more = new HashMap<>(ROLLBACK);
        more.putAll(Map.of("action", "SCALE", "parameters", Map.of("replicas", 4), "reason", "More people than usual"));
        SANDBOX.healthy = false;
        UUID id = UUID.fromString(json(ask(incident, more).andExpect(status().isAccepted())).get("id").asString());
        until(id, "WAITING_APPROVAL");
        decide("anna", "APPROVER", id, "APPROVE").andExpect(status().isOk());
        String label = until(id, "UNDONE").get("number").asString();
        var history = read(ravi(), "/api/v1/service-changes?service=shop");
        assertThat(history.at("/0/summary").asString()).isEqualTo(label + " was undone");
        assertThat(history.at("/1/summary").asString()).isEqualTo(label + ": scale {\"replicas\": 4}");
        assertThat(history.at("/1/kind").asString()).isEqualTo("CONFIG");
        assertThat(history.at("/1/version").isNull()).isTrue();
    }

    @Test
    void aLostAnswerCountsAsUnhealthyAndTheCommandIsNeverSentAgain() throws Exception {
        UUID incident = trouble();
        for (String how : List.of("lost", "500")) {
            SANDBOX.command = how;
            UUID id = approved(incident);
            assertThat(until(id, "UNDONE").get("detail").asString()).startsWith("The answer to the command was lost");
            assertThat(SANDBOX.commandsOf(id)).isEqualTo(1);
            assertThat(SANDBOX.undosOf(id)).isEqualTo(1);
        }
    }

    @Test
    void aCommandThatNeverCameIsNoChangeInTheHistory() throws Exception {
        UUID incident = trouble();
        SANDBOX.command = "500";
        SANDBOX.neverCame = true;
        UUID id = approved(incident);
        assertThat(until(id, "UNDONE").get("detail").asString())
                .isEqualTo("The answer to the command was lost. The command never came");
        assertThat(read(ravi(), "/api/v1/service-changes?service=shop")).isEmpty();
    }

    @Test
    void anUndoIsTriedThreeTimesAndThenAPersonIsCalled() throws Exception {
        UUID incident = trouble();
        SANDBOX.healthy = false;
        SANDBOX.failsUndos = 2;
        UUID id = approved(incident);
        until(id, "UNDONE");
        assertThat(SANDBOX.undosOf(id)).isEqualTo(3);
        SANDBOX.failsUndos = 3;
        SANDBOX.command = "500";
        id = approved(incident);
        JsonNode seen = until(id, "NEEDS_PERSON");
        assertThat(seen.get("detail").asString())
                .isEqualTo("The answer to the command was lost. It could not be undone: the sandbox does not answer");
        assertThat(SANDBOX.undosOf(id)).isEqualTo(3);
    }

    @Test
    void healthThatCannotBeReadIsNotHealth() throws Exception {
        UUID incident = trouble();
        SANDBOX.losesHealth = 11; // the twelfth and last look is good, which is not long enough
        UUID id = approved(incident);
        assertThat(until(id, "UNDONE").get("detail").asString()).startsWith("The service did not stay well for long enough");
        SANDBOX.losesHealth = 1000;
        id = approved(incident);
        assertThat(until(id, "UNDONE").get("detail").asString()).startsWith("The health after the change could not be read");
    }

    @Test
    void theSandboxMayRefuseTheCommand() throws Exception {
        UUID incident = trouble();
        SANDBOX.command = "REFUSED";
        assertThat(until(approved(incident), "NEEDS_PERSON").get("detail").asString())
                .isEqualTo("The sandbox refused the command: It says REFUSED");
        SANDBOX.command = "422";
        UUID id = approved(incident);
        assertThat(until(id, "NEEDS_PERSON").get("detail").asString()).startsWith("The command was not carried out: 422");
        assertThat(SANDBOX.undosOf(id)).isZero();
    }

    @Test
    void whatDoesNotHelpInTheSimulationNeverGetsToThePeople() throws Exception {
        UUID incident = trouble();
        SANDBOX.helps = false;
        assertThat(until(asked(incident), "SIMULATION_FAILED").get("detail").asString())
                .isEqualTo("The simulation shows that it does not help: db would get worse");
        SANDBOX.warns = false;
        assertThat(until(asked(incident), "SIMULATION_FAILED").get("detail").asString())
                .isEqualTo("The simulation shows that it does not help");
        SANDBOX.refusesToTry = "{\"detail\":\"replicas has to be between 1 and 20\"}";
        assertThat(until(asked(incident), "SIMULATION_FAILED").get("detail").asString())
                .isEqualTo("The sandbox refused to try it: replicas has to be between 1 and 20");
        SANDBOX.refusesToTry = "";
        assertThat(until(asked(incident), "SIMULATION_FAILED").get("detail").asString()).startsWith("The sandbox refused to try it: ");
        SANDBOX.reset();
        SANDBOX.losesSimulations = 3;
        assertThat(until(asked(incident), "SIMULATION_FAILED").get("detail").asString()).isEqualTo("The sandbox does not answer");
        SANDBOX.losesSimulations = 2;
        until(asked(incident), "WAITING_APPROVAL");
    }

    @Test
    void thePolicyDecidesFirstAndItsSilenceIsANo() throws Exception {
        UUID incident = trouble();
        POLICY.denies = "SCALE is not allowed here";
        assertThat(until(asked(incident), "DENIED").get("detail").asString())
                .isEqualTo("The policy says no: SCALE is not allowed here");
        for (String odd : List.of("{}", "nothing", "{\"result\":{\"allow\":true}}")) {
            POLICY.empty = odd;
            assertThat(until(asked(incident), "DENIED").get("detail").asString())
                    .isEqualTo("The policy does not answer, and without it nothing is changed");
        }
        POLICY.reset();
        POLICY.web.broken = 503;
        until(asked(incident), "DENIED");
        assertThat(stateOf(incident)).isEqualTo("NEEDS_PERSON");
    }

    @Test
    void aFreezeStopsAChangeThatIsApprovedAlready() throws Exception {
        UUID incident = trouble();
        UUID id = waiting(incident);
        putAs(as("vera", "VIEWER"), "/api/v1/freeze", Map.of("frozen", true, "reason", "Black Friday")).andExpect(status().isForbidden());
        putAs(ravi(), "/api/v1/freeze", Map.of("frozen", true, "reason", "Black Friday")).andExpect(status().isOk())
                .andExpect(jsonPath("$.changedBy").value("ravi"));
        decide("anna", "APPROVER", id, "APPROVE").andExpect(status().isOk());
        assertThat(until(id, "DENIED").get("detail").asString()).isEqualTo("The policy says no: Changes are frozen");
        assertThat(SANDBOX.commandsOf(id)).isZero();
        putAs(ravi(), "/api/v1/freeze", Map.of("frozen", false, "reason", "It is over")).andExpect(status().isForbidden());
        putAs(as("olga", "PLATFORM_ADMIN"), "/api/v1/freeze", Map.of("frozen", false, "reason", "It is over")).andExpect(status().isOk());
        assertThat(read(ravi(), "/api/v1/freeze").get("frozen").asBoolean()).isFalse();
        assertThat(auditCount("changes.frozen")).isEqualTo(1);
        assertThat(auditCount("changes.allowed")).isEqualTo(1);
    }

    @Test
    void itTakesOthersToApprove() throws Exception {
        POLICY.approvals = 2;
        UUID incident = trouble();
        UUID id = waiting(incident);
        decide("ravi", "APPROVER", id, "APPROVE").andExpect(status().isForbidden())
                .andExpect(jsonPath("$.detail").value("Somebody else has to approve your request"));
        decide("mia", "RESPONDER", id, "APPROVE").andExpect(status().isForbidden());
        decide("vera", "VIEWER", id, "APPROVE").andExpect(status().isForbidden());
        decide("anna", "APPROVER", id, "APPROVE").andExpect(status().isOk());
        decide("anna", "APPROVER", id, "APPROVE").andExpect(status().isConflict());
        assertThat(statusOf(id)).isEqualTo("WAITING_APPROVAL");
        decide("omar", "APPROVER", id, "APPROVE").andExpect(status().isOk());
        until(id, "VERIFIED");
        decide("nora", "APPROVER", id, "APPROVE").andExpect(status().isConflict());
        assertThatThrownBy(() -> sql.sql("INSERT INTO approval SELECT change_id, 'ravi', 'ravi', requester_id, true, null, at "
                + "FROM approval WHERE change_id = ? LIMIT 1").param(id).update()).isInstanceOf(DataIntegrityViolationException.class);
    }

    @Test
    void anApproverMayRejectAndTheOneWhoAskedMayTakeItBack() throws Exception {
        UUID incident = trouble();
        UUID id = waiting(incident);
        decide("anna", "APPROVER", id, "REJECT").andExpect(status().isOk());
        assertThat(until(id, "REJECTED").get("detail").asString()).isEqualTo("Rejected by anna: I looked at the simulation");
        UUID own = waiting(incident);
        postAs(ravi(), "/api/v1/changes/" + own + "/approvals", Map.of("decision", "REJECT")).andExpect(status().isOk());
        assertThat(until(own, "REJECTED").get("detail").asString()).isEqualTo("Rejected by ravi");
    }

    @Test
    void afterOneNoNobodyCanSayYes() throws Exception {
        UUID id = waiting(trouble());
        dbos.cancelWorkflow(id.toString()); // so that the change stays where it is
        sql.sql("INSERT INTO approval VALUES (?, 'anna', 'anna', 'ravi', false, null, now())").param(id).update();
        decide("omar", "APPROVER", id, "APPROVE").andExpect(status().isConflict())
                .andExpect(jsonPath("$.detail").value("You have decided already, or somebody rejected it"));
    }

    @Test
    void anAdviceThatAPersonChangedIsTheirs() throws Exception {
        UUID incident = trouble();
        service("db", 2);
        for (Map<String, Object> other : List.<Map<String, Object>>of(Map.of("service", "db"),
                Map.of("parameters", Map.of("to", "v0")), Map.of("risk", "MEDIUM"))) {
            Map<String, Object> wish = new HashMap<>(ROLLBACK);
            wish.putAll(other);
            UUID id = UUID.fromString(json(ask(incident, wish)).get("id").asString());
            assertThat(until(id, "WAITING_APPROVAL").get("byAgents").asBoolean()).isFalse();
            decide("anna", "APPROVER", id, "REJECT");
            until(id, "REJECTED");
        }
    }

    @Test
    void nobodyDecidesForThreeDays() throws Exception {
        UUID incident = trouble();
        UUID id = waiting(incident);
        clock.ahead(Duration.ofHours(73));
        // The saga looks by itself after a while; until then an approval is refused.
        decide("anna", "APPROVER", id, "APPROVE").andExpect(status().isConflict());
        assertThat(until(id, "EXPIRED").get("detail").asString()).isEqualTo("Nobody decided in time");
    }

    @Test
    void onlyOneChangeAtATimeAndOnlyForWhatIsKnown() throws Exception {
        UUID incident = trouble();
        ask(incident, Map.of("action", "ROLLBACK", "service", "moon", "parameters", Map.of(), "risk", "LOW", "reason", "0123456789"))
                .andExpect(status().isUnprocessableContent());
        ask(incident, Map.of("action", "SCALE", "service", "shop", "parameters", Map.of("replicas", List.of(1)), "risk", "LOW",
                "reason", "0123456789")).andExpect(status().isUnprocessableContent());
        ask(incident, Map.of("action", "DELETE", "service", "shop", "parameters", Map.of(), "risk", "LOW", "reason", "0123456789"))
                .andExpect(status().isBadRequest());
        UUID id = waiting(incident);
        ask(incident, ROLLBACK).andExpect(status().isConflict())
                .andExpect(jsonPath("$.detail").value("A change for this incident is on its way already"));
        postAs(ravi(), "/api/v1/incidents/" + incident + "/closing", Map.of("outcome", "FALSE_ALARM", "note", "It was nothing"))
                .andExpect(status().isConflict());
        UUID other = fires("elsewhere", "HighErrorRate");
        ask(other, ROLLBACK).andExpect(status().isConflict())
                .andExpect(jsonPath("$.detail").value("Another change of shop is on its way"));
        decide("anna", "APPROVER", id, "REJECT");
        until(id, "REJECTED");
        UUID scale = UUID.fromString(json(ask(incident, Map.of("action", "SCALE", "service", "shop", "parameters",
                Map.of("replicas", 6), "risk", "MEDIUM", "reason", "More room for the traffic"))).get("id").asString());
        assertThat(until(scale, "WAITING_APPROVAL").get("byAgents").asBoolean()).isFalse();
        decide("anna", "APPROVER", scale, "REJECT");
        until(scale, "REJECTED");
        UUID setting = UUID.fromString(json(ask(incident, Map.of("action", "SET_CONFIG", "service", "shop", "parameters",
                Map.of("name", "DB_POOL_SIZE", "value", 40), "risk", "MEDIUM", "reason", "The pool is too small"))).get("id").asString());
        assertThat(until(setting, "WAITING_APPROVAL").at("/parameters/name").asString()).isEqualTo("DB_POOL_SIZE");
        company = "somebody-else";
        mvc.perform(get("/api/v1/changes/" + id).with(ravi())).andExpect(status().isNotFound());
        decide("anna", "APPROVER", id, "APPROVE").andExpect(status().isNotFound());
    }

    @Test
    void closedIncidentsGetNoChanges() throws Exception {
        UUID incident = trouble();
        postAs(ravi(), "/api/v1/incidents/" + incident + "/closing", Map.of("outcome", "FALSE_ALARM", "note", "It was nothing"));
        ask(incident, ROLLBACK).andExpect(status().isConflict()).andExpect(jsonPath("$.detail").value("This incident is closed"));
    }

    @Test
    void aSagaThatWasLeftBehindGoesOn() throws Exception {
        UUID incident = trouble();
        UUID id = waiting(incident);
        assertThat(changes.sweep()).isZero();
        sql.sql("UPDATE change SET updated_at = updated_at - interval '1 hour' WHERE id = ?").param(id).update();
        changes.sweep(); // it is still running
        dbos.cancelWorkflow(id.toString());
        sql.sql("UPDATE change SET updated_at = updated_at - interval '1 hour' WHERE id = ?").param(id).update();
        changes.sweep(); // it ended without finishing the change, so it starts afresh
        until(id, "WAITING_APPROVAL");
        dbos.cancelWorkflow(id.toString());
        dbos.deleteWorkflow(id.toString());
        eventually(() -> {
            sql.sql("UPDATE change SET updated_at = updated_at - interval '1 hour' WHERE id = ?").param(id).update();
            return changes.sweep() == 1;
        });
        changes.wakeUp(UUID.randomUUID()); // nobody there: only a line in the log
        until(id, "WAITING_APPROVAL");
        decide("anna", "APPROVER", id, "APPROVE").andExpect(status().isOk());
        until(id, "VERIFIED");
        assertThat(SANDBOX.commandsOf(id)).isEqualTo(1);
    }

    @Test
    void aSagaThatBrokeAfterItsCommandTakesTheChangeBack() throws Exception {
        UUID incident = trouble();
        UUID id = approved(incident);
        until(id, "VERIFIED");
        // As it is when the saga gave up between the command and its end, long ago.
        sql.sql("UPDATE change SET status = 'CHECKING', finished_at = NULL, expires_at = expires_at - interval '4 days', "
                + "updated_at = updated_at - interval '1 hour' WHERE id = ?").param(id).update();
        POLICY.denies = "Not now";
        SANDBOX.helps = false; // the copy has the change already
        assertThat(changes.sweep()).isEqualTo(1);
        eventually(() -> sql.sql("SELECT finished_at IS NOT NULL FROM change WHERE id = ?").param(id).query(Boolean.class).single());
        assertThat(change(id).get("detail").asString())
                .isEqualTo("The service stopped while the command was being sent. Put back as it was");
        assertThat(statusOf(id)).isEqualTo("UNDONE");
        assertThat(SANDBOX.commandsOf(id)).isEqualTo(1);
        assertThat(SANDBOX.undosOf(id)).isEqualTo(1);
    }

    @Test
    void aStepThatRunsAgainAfterARestartSendsNothingTwice() throws Exception {
        UUID incident = trouble();
        UUID id = approved(incident);
        until(id, "VERIFIED");
        assertThat(steps.command(id.toString()).detail()).isEqualTo("The service stopped while the command was being sent");
        assertThat(steps.finish(id.toString(), Change.Status.UNDONE, "x")).isEqualTo("VERIFIED");
        steps.waitForPeople(id.toString());
        assertThat(SANDBOX.commandsOf(id)).isEqualTo(1);
    }

    @Test
    void theBoundaryGivesNoPermitWithoutPeopleOrTime() throws Exception {
        UUID incident = trouble();
        UUID id = waiting(incident);
        assertThat(steps.command(id.toString()).detail()).endsWith("is not approved");
        dbos.cancelWorkflow(id.toString());
        sql.sql("UPDATE change SET status = 'APPROVED' WHERE id = ?").param(id).update();
        assertThat(steps.command(id.toString()).detail()).endsWith("was not approved by enough people");
        sql.sql("INSERT INTO approval VALUES (?, 'anna', 'anna', 'ravi', true, null, now()), (?, 'omar', 'omar', 'ravi', false, null, now())")
                .params(id, id).update();
        assertThat(steps.command(id.toString()).detail()).endsWith("was not approved by enough people");
        sql.sql("DELETE FROM approval WHERE person_id = 'omar'").update();
        clock.ahead(Duration.ofHours(73));
        assertThat(steps.command(id.toString()).detail()).startsWith("The time for CHG-");
        assertThat(SANDBOX.commandsOf(id)).isZero();
    }
}
