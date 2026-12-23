# Author: Animesh Kumar Dubey
#
# Who may change what. The API asks for data.opspilot.change before a change is tried and again just
# before it runs, and takes no answer for a no.
package opspilot.change

import rego.v1

# What a command may do. The sandbox checks the same limits once more.
settings := {"DB_POOL_SIZE": {"low": 5, "high": 200}, "RETRY_LIMIT": {"low": 0, "high": 5}}

most_replicas := 20

most_changes_in_an_hour := 3

default allow := false

allow if count(reasons) == 0

# A question with a gap in it would slip past the rules below, so it is refused.
reasons contains "The question is not complete" if not complete

complete if {
	is_string(input.service)
	is_string(input.action)
	is_object(input.parameters)
	is_boolean(input.frozen)
	is_number(input.tier)
	is_number(input.changesInTheLastHour)
	input.risk in {"LOW", "MEDIUM", "HIGH"}
}

reasons contains "Changes are frozen for this company" if input.frozen

reasons contains sprintf("%v is not an allowed action", [input.action]) if not input.action in {"ROLLBACK", "RESTART", "SCALE", "SET_CONFIG"}

reasons contains sprintf("%v takes no parameters", [input.action]) if {
	input.action in {"ROLLBACK", "RESTART"}
	count(input.parameters) > 0
}

reasons contains sprintf("SCALE takes replicas, a whole number from 1 to %d", [most_replicas]) if {
	input.action == "SCALE"
	not replicas_fit
}

replicas_fit if {
	object.keys(input.parameters) == {"replicas"}
	whole(input.parameters.replicas)
	input.parameters.replicas >= 1
	input.parameters.replicas <= most_replicas
}

reasons contains "SET_CONFIG takes a name from the list and a value inside its limits" if {
	input.action == "SET_CONFIG"
	not setting_fits
}

setting_fits if {
	object.keys(input.parameters) == {"name", "value"}
	limits := settings[input.parameters.name]
	whole(input.parameters.value)
	input.parameters.value >= limits.low
	input.parameters.value <= limits.high
}

whole(value) if {
	is_number(value)
	floor(value) == value
}

# One service that is changed again and again needs a person, not another change.
reasons contains sprintf("%s had %d changes in the last hour", [input.service, input.changesInTheLastHour]) if {
	input.changesInTheLastHour >= most_changes_in_an_hour
}

# With one replica an important service is away whenever that one restarts.
reasons contains "A tier 1 service needs at least 2 replicas" if {
	input.tier == 1
	input.action == "SCALE"
	input.parameters.replicas == 1
}

# How many people other than the requester have to agree.
default approvals := 1

approvals := 2 if {
	input.tier == 1
	input.risk == "HIGH"
}
