# Author: Animesh Kumar Dubey
package opspilot.change_test

import data.opspilot.change
import rego.v1

rollback := {
	"tenant": "northwind", "service": "shop", "tier": 2, "action": "ROLLBACK", "parameters": {}, "risk": "LOW",
	"severity": "SEV2", "frozen": false, "changesInTheLastHour": 0,
}

wish(changed) := object.union(rollback, changed)

scale(replicas) := wish({"action": "SCALE", "parameters": {"replicas": replicas}})

setting(name, value) := wish({"action": "SET_CONFIG", "parameters": {"name": name, "value": value}})

test_ordinary_changes_need_one_approval if {
	every one in [rollback, wish({"action": "RESTART"}), scale(1), scale(20), setting("DB_POOL_SIZE", 40), setting("RETRY_LIMIT", 0)] {
		change.allow with input as one
		change.reasons == set() with input as one
		change.approvals == 1 with input as one
	}
}

test_a_freeze_stops_everything if {
	change.reasons == {"Changes are frozen for this company"} with input as wish({"frozen": true})
	not change.allow with input as wish({"frozen": true})
}

test_only_what_is_on_the_list if {
	change.reasons == {"DELETE is not an allowed action"} with input as wish({"action": "DELETE"})
	change.reasons == {"ROLLBACK takes no parameters"} with input as wish({"parameters": {"to": "v1"}})
}

test_replicas_have_limits if {
	every wrong in [0, 21, 2.5, "3", null] {
		change.reasons == {"SCALE takes replicas, a whole number from 1 to 20"} with input as scale(wrong)
	}
	not change.allow with input as wish({"action": "SCALE"})
	not change.allow with input as wish({"action": "SCALE", "parameters": {"replicas": 3, "force": true}})
}

test_settings_have_limits if {
	every wrong in [["DB_POOL_SIZE", 4], ["DB_POOL_SIZE", 201], ["RETRY_LIMIT", -1], ["RETRY_LIMIT", 6], ["PASSWORD", 1], ["RETRY_LIMIT", "1"]] {
		not change.allow with input as setting(wrong[0], wrong[1])
	}
	not change.allow with input as wish({"action": "SET_CONFIG", "parameters": {"name": "RETRY_LIMIT"}})
}

test_a_service_is_not_changed_again_and_again if {
	change.allow with input as wish({"changesInTheLastHour": 2})
	change.reasons == {"shop had 3 changes in the last hour"} with input as wish({"changesInTheLastHour": 3})
}

test_an_important_service_keeps_two_replicas if {
	change.reasons == {"A tier 1 service needs at least 2 replicas"} with input as object.union(scale(1), {"tier": 1})
	change.allow with input as object.union(scale(2), {"tier": 1})
}

test_a_risky_change_of_an_important_service_needs_two_people if {
	change.approvals == 2 with input as wish({"tier": 1, "risk": "HIGH"})
	change.approvals == 1 with input as wish({"tier": 1, "risk": "MEDIUM"})
	change.approvals == 1 with input as wish({"tier": 2, "risk": "HIGH"})
}

test_without_an_input_the_answer_is_no if {
	not change.allow with input as {}
	every gap in ["service", "action", "parameters", "frozen", "tier", "changesInTheLastHour", "risk"] {
		not change.allow with input as object.remove(rollback, [gap])
	}
}
