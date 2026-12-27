# Author: Animesh Kumar Dubey
"""An investigation: a supervisor and five specialists as a LangGraph graph.

    triage -> supervisor <-> correlation, hypothesis, runbook, planner -> guard

The specialists collect facts with read-only tools and argue with a language model. What the model says
only counts where the facts carry it: an advice that names a made-up fact does not stand, confidence is
capped by the facts, and a change has to be on the list and fit the cause. Every finished step is saved
in PostgreSQL, so an investigation that was cut off goes on where it stopped. It has 12 model calls and
a time limit, and when it cannot finish it says so, and a person takes over.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from app import answers, telemetry
from app.answers import PROMPTS
from app.evidence import WORDS, Evidence
from app.model import Model
from app.resilience import Unavailable

log = logging.getLogger("opspilot.investigation")
MOST_CALLS = 12
SECONDS = 170.0
SURE_ENOUGH = 0.6
FRESH_SECONDS = 300
LOOK_BACK = (60, 360)  # minutes in the first round and in the second
MOST_SERVICES = 6
LIMITS = {"replicas": (1, 20), "DB_POOL_SIZE": (5, 200), "RETRY_LIMIT": (0, 5)}
ACTIONS = {
    "ROLLBACK": "Go back to the version that ran before. No parameters. Can be undone.",
    "RESTART": "Start every replica again, one after the other. No parameters. Cannot be undone.",
    "SCALE": "Change the number of replicas. Parameter: replicas, 1 to 20. Can be undone.",
    "SET_CONFIG": "Change one setting. Parameters: name (DB_POOL_SIZE 5 to 200, RETRY_LIMIT 0 to 5) and value. "
    "Can be undone.",
    "NONE": "None of these repairs it, so a person has to act.",
}

# What the runbooks use against each cause. Nothing on the list repairs the others.
REPAIRS = {
    "BAD_DEPLOY": ("ROLLBACK",),
    "BAD_CONFIG": ("SET_CONFIG",),
    "MEMORY_LEAK": ("ROLLBACK", "RESTART"),
    "TRAFFIC_SPIKE": ("SCALE",),
    "CONSUMER_LAG": ("SCALE",),
}


class State(TypedDict, total=False):
    tenant: str
    incident: dict[str, Any]
    until: float
    facts: list[dict[str, Any]]
    steps: list[dict[str, Any]]
    gaps: list[str]
    invented: list[str]
    calls: int
    rounds: int
    next: str
    triage: dict[str, Any]
    candidates: list[dict[str, Any]]
    root: str
    story: str
    hypotheses: list[dict[str, Any]]
    runbooks: list[dict[str, Any]]
    similar: list[dict[str, Any]]
    advice: str
    plan: dict[str, Any]
    result: dict[str, Any]


def plan_problem(plan: dict[str, Any], facts: Evidence, root: str) -> str | None:
    """Why this change may not even be proposed. The sandbox and the policy check it again."""
    action, given = plan["action"], plan["parameters"]
    codes = facts.codes(root)
    if action != "NONE" and facts.undone(root):
        return f"a repair of {root} was undone a moment ago, so there is more to it"
    if action in ("ROLLBACK", "RESTART") and given:
        return f"{action} takes no parameters"
    if action == "ROLLBACK" and "DEPLOYED" not in codes:
        return f"nothing was deployed to {root}"
    if action == "SCALE" and not (set(given) == {"replicas"} and _within("replicas", given["replicas"])):
        return "the number of replicas is missing or outside 1 to 20"
    if action == "SET_CONFIG" and not (
        set(given) == {"name", "value"}
        and given["name"] in ("DB_POOL_SIZE", "RETRY_LIMIT")
        and _within(given["name"], given["value"])
    ):
        return "this setting may not be changed, or not to this value"
    return None


def _within(name: str, value: Any) -> bool:
    low, high = LIMITS[name]
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


class Investigator:
    def __init__(
        self,
        tools: Callable[..., dict[str, Any]],
        model: Model,
        saver: BaseCheckpointSaver | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.tools, self.model, self.clock = tools, model, clock
        graph = StateGraph(State)
        specialists = {
            "correlation": self._correlation,
            "hypothesis": self._hypothesis,
            "runbook": self._runbook,
            "planner": self._planner,
        }
        graph.add_node("triage", self._triage)
        graph.add_node("supervisor", self._supervisor)
        graph.add_node("guard", self._guard)
        graph.add_edge(START, "triage")
        graph.add_edge("triage", "supervisor")
        for name, step in specialists.items():
            graph.add_node(name, step)
            graph.add_edge(name, "supervisor")
        graph.add_conditional_edges("supervisor", lambda state: state["next"], [*specialists, "guard"])
        graph.add_edge("guard", END)
        self.graph = graph.compile(checkpointer=saver)
        self.keeps = saver is not None

    def run(
        self, run_id: str, tenant: str, incident: dict[str, Any], tell: Callable[[dict[str, Any]], None]
    ) -> dict[str, Any]:
        """Calls ``tell`` after each step. An investigation that was cut off goes on with the next one.

        Raises Unavailable when the model or the time is used up.
        """
        config: dict[str, Any] = {"configurable": {"thread_id": run_id}, "recursion_limit": 40}
        begin: State | None = {
            "tenant": tenant, "incident": incident, "until": self.clock() + SECONDS, "facts": [], "steps": [],
            "gaps": [], "invented": [], "calls": 0, "rounds": 0,
        }  # fmt: skip
        if self.keeps:
            kept = self.graph.get_state(config).values
            if kept.get("result"):
                return kept["result"]
            if kept:
                log.info("The investigation %s goes on after %d steps", run_id, len(kept["steps"]))
                self.graph.update_state(config, {"until": self.clock() + SECONDS, "invented": kept.get("invented", [])})
                begin = None
        began = time.monotonic()
        for update in self.graph.stream(begin, config, stream_mode="updates"):
            for change in update.values():
                if change.get("steps"):
                    tell(change["steps"][-1])
        telemetry.seconds.record(time.monotonic() - began)
        return change["result"]

    # Helpers that every agent uses.

    def _ask(self, state: State, agent: str, question: dict[str, Any], form: type) -> Any:
        left = state["until"] - self.clock()
        if left <= 0:
            raise Unavailable("the investigation ran out of time")
        if state["calls"] >= MOST_CALLS:
            raise Unavailable("the investigation used up its model calls")
        state["calls"] += 1
        return self.model.ask(state["tenant"], PROMPTS[agent], question, form, left)

    def _use(self, state: State, tool: str, otherwise: Any, field: str, **arguments: Any) -> Any:
        """What a tool found, or a visible gap."""
        try:
            return self.tools(tool, state["tenant"], **arguments)[field]
        except Unavailable as error:
            log.warning("The tool %s did not help: %s", tool, error)
            state["gaps"].append(f"The tool {tool.replace('_', ' ')} did not answer")
            return otherwise

    @staticmethod
    def _cited(state: State, agent: str, facts: Evidence, ids: list[str]) -> list[str]:
        """The facts that exist. An agent that named another one is remembered for the guard."""
        known = facts.known(ids)
        if len(known) < len(set(ids)):
            state["invented"].append(agent)
        return known

    def _done(self, state: State, agent: str, summary: str, cited: list[str], facts: Evidence, **found: Any) -> State:
        step = {"agent": agent, "summary": summary, "evidence": cited, "at": datetime.now(UTC).isoformat()}
        return {
            "steps": [*state["steps"], step],
            "facts": facts.plain(),
            "gaps": list(dict.fromkeys(state["gaps"])),
            "invented": list(dict.fromkeys(state["invented"])),
            "calls": state["calls"],
            **found,
        }

    @staticmethod
    def _age(incident: dict[str, Any]) -> int:
        """Minutes since the incident opened."""
        opened = datetime.fromisoformat(incident["openedAt"])
        return max(int((datetime.now(UTC) - opened).total_seconds() // 60), 0)

    # The agents.

    def _triage(self, state: State) -> State:
        facts, incident = Evidence(state["facts"]), state["incident"]
        service = incident["service"]
        profile = self._use(state, "service_profile", None, "profile", service=service)
        facts.signals(service, self._use(state, "signal_summary", [], "signals", service=service))
        score = self._use(state, "anomaly_score", None, "verdict", service=service)
        facts.anomaly(service, "anomaly", score)
        facts.impact(service, self._use(state, "impact_of", [], "impact", service=service))
        question = {"incident": incident, "service": profile, "facts": facts.plain()}
        said = self._ask(state, "triage", question, answers.Triage)
        cited = self._cited(state, "triage", facts, said.evidence)
        return self._done(state, "triage", said.summary, cited, facts,
                          triage={"severity": said.severity, "kind": said.kind, "summary": said.summary})  # fmt: skip

    def _allowed(self, state: State) -> list[str]:
        """What makes sense next. The model only chooses where there is a choice."""
        if not state["rounds"]:
            return ["correlation"]
        if not state.get("hypotheses"):
            return ["hypothesis"]
        again = ["correlation"] if state["rounds"] < 2 and state["hypotheses"][0]["confidence"] < SURE_ENOUGH else []
        if state.get("advice") is None:
            return [*again, "runbook"]
        if state.get("plan") is None:
            return ["planner"]
        return ["guard"]

    def _supervisor(self, state: State) -> State:
        allowed = self._allowed(state)
        if len(allowed) == 1:
            return {"next": allowed[0]}
        question = {"allowed": allowed, "hypotheses": state["hypotheses"], "round": state["rounds"],
                    "gaps": state["gaps"]}  # fmt: skip
        said = self._ask(state, "supervisor", question, answers.NextStep)
        chosen = said.next if said.next in allowed else allowed[-1]
        facts = Evidence(state["facts"])
        return self._done(state, "supervisor", f"{chosen.capitalize()} next: {said.why}", [], facts, next=chosen)

    def _correlation(self, state: State) -> State:
        facts, incident = Evidence(state["facts"]), state["incident"]
        minutes = LOOK_BACK[state["rounds"]]
        # Older lines may belong to something that was repaired already.
        recent = 60 if state["rounds"] else self._age(incident) + 3
        waiting, looked = [incident["service"]], []
        while waiting and len(looked) < MOST_SERVICES:
            service = waiting.pop(0)
            profile = self._use(state, "service_profile", None, "profile", service=service) or {"calls": []}
            looked.append({"service": service, "calls": profile["calls"]})
            lines = self._use(state, "log_complaints", [], "complaints", service=service, minutes=recent)
            facts.complaints(service, lines)
            if profile["calls"]:
                facts.calls(service, self._use(state, "calls_of", [], "calls", service=service))
            for called in profile["calls"]:
                facts.signals(called, self._use(state, "signal_summary", [], "signals", service=called))
                if facts.unwell(called) and called not in [*waiting, *(seen["service"] for seen in looked)]:
                    waiting.append(called)
        names = [seen["service"] for seen in looked]
        facts.changes(self._use(state, "recent_changes", [], "changes", services=names, minutes=minutes))
        candidates = [
            {**seen, "unwell": facts.unwell(seen["service"]), "signs": sorted(facts.codes(seen["service"]))}
            for seen in looked
        ]
        question = {"incident": incident, "candidates": candidates, "facts": facts.plain()}
        said = self._ask(state, "correlation", question, answers.Correlation)
        root = said.root_service if said.root_service in names else incident["service"]
        found = {"root": root, "story": said.story, "candidates": candidates, "rounds": state["rounds"] + 1}
        cited = self._cited(state, "correlation", facts, said.evidence)
        return self._done(state, "correlation", said.story, cited, facts, hypotheses=[], **found)

    def _hypothesis(self, state: State) -> State:
        facts, root = Evidence(state["facts"]), state["root"]
        question = {"rootService": root, "story": state["story"], "facts": facts.plain(), "causes": WORDS}
        said = self._ask(state, "hypothesis", question, answers.Hypotheses)
        found = []
        for idea in said.hypotheses:
            support, behind = facts.support(idea.cause, root)
            found.append({
                "cause": idea.cause, "title": WORDS[idea.cause], "service": root, "explanation": idea.explanation,
                "confidence": min(round(idea.confidence, 2), support), "support": support,
                "evidence": list(dict.fromkeys([*behind, *self._cited(state, "hypothesis", facts, idea.evidence)])),
            })  # fmt: skip
        found.sort(key=lambda idea: -idea["confidence"])
        best = found[0]
        summary = f"{best['title']} ({best['confidence']:.0%} sure): {best['explanation']}"
        return self._done(state, "hypothesis", summary, best["evidence"], facts, hypotheses=found)

    def _runbook(self, state: State) -> State:
        facts, best = Evidence(state["facts"]), state["hypotheses"][0]
        text = f"{best['title']}. {best['explanation']}"
        sections = self._use(state, "search_runbooks", [], "found", text=text)
        similar = self._use(state, "similar_incidents", [], "found", text=text)
        question = {"hypothesis": best, "sections": sections, "pastIncidents": similar}
        said = self._ask(state, "runbook", question, answers.RunbookChoice)
        chosen = [section for section in sections if section["id"] in said.sections]
        if not chosen:
            state["gaps"].append("No runbook fits")
        titles = ", ".join(section["title"] for section in chosen) or "no runbook"
        return self._done(state, "runbook", f"{said.advice} (from {titles})", [], facts, runbooks=chosen,
                          similar=similar, advice=said.advice)  # fmt: skip

    def _planner(self, state: State) -> State:
        facts, root = Evidence(state["facts"]), state["root"]
        question = {
            "rootService": root, "hypothesis": state["hypotheses"][0], "runbooks": state["runbooks"],
            "advice": state["advice"], "facts": facts.plain(), "actions": ACTIONS,
        }  # fmt: skip
        said = self._ask(state, "planner", question, answers.Plan)
        plan = {**said.model_dump(), "service": root, "evidence": self._cited(state, "planner", facts, said.evidence)}
        if said.runbook not in [section["id"] for section in state["runbooks"]]:
            plan["runbook"] = None
        problem = plan_problem(plan, facts, root)
        if problem:
            state["gaps"].append(f"A change was proposed that is not allowed: {problem}")
            plan |= {"action": "NONE", "parameters": {}}
        summary = "None of the allowed changes repairs it" if plan["action"] == "NONE" else shown(plan)
        return self._done(state, "planner", f"{summary}. {said.reason}", plan["evidence"], facts, plan=plan)

    def _guard(self, state: State) -> State:
        """Rules, and no model: may the advice stand as it is?"""
        facts, best, plan = Evidence(state["facts"]), state["hypotheses"][0], state["plan"]
        age = facts.seconds_old([*best["evidence"], *plan["evidence"]])
        repairs = REPAIRS.get(best["cause"], ())
        fits, invented = plan["action"] in (*repairs, "NONE"), ", ".join(state["invented"])
        checks = [
            ("sure enough", best["confidence"] >= SURE_ENOUGH, f"{best['confidence']:.0%} sure"),
            ("backed by facts", len(best["evidence"]) >= 2, f"{len(best['evidence'])} facts speak for it"),
            ("nothing made up", not invented, f"Made-up facts from: {invented or 'nobody'}"),
            ("fresh", age <= FRESH_SECONDS, f"The oldest measurement was taken {age:.0f} seconds ago"),
            ("fits the cause", fits, f"The runbooks use {' or '.join(repairs) or 'no change'} against it"),
            ("complete", not state["gaps"], "; ".join(state["gaps"]) or "Every tool answered"),
            ("in a runbook", bool(state["runbooks"]), f"{len(state['runbooks'])} sections apply"),
        ]
        sound = all(passed for _, passed, _ in checks)
        proposal = None if plan["action"] == "NONE" else {
            key: plan[key]
            for key in ("action", "service", "parameters", "risk", "reason", "expected", "evidence", "runbook")
        }  # fmt: skip
        summary = "The advice stands" if sound else "A person should look closer before anything is changed"
        done = self._done(state, "guard", summary, [], facts)
        return {**done, "result": {
            "status": "DONE" if sound and proposal else "NEEDS_PERSON",
            "severity": state["triage"]["severity"],
            "summary": state["triage"]["summary"],
            "story": state["story"],
            "rootService": state["root"],
            "rootCause": best["cause"],
            "rootCauseTitle": best["title"],
            "confidence": best["confidence"],
            "hypotheses": state["hypotheses"],
            "evidence": facts.plain(),
            "runbooks": state["runbooks"],
            "similarIncidents": state["similar"],
            "proposal": proposal,
            "checks": [{"name": name, "passed": passed, "detail": detail} for name, passed, detail in checks],
            "steps": done["steps"],
            "modelCalls": state["calls"],
        }}  # fmt: skip


def shown(plan: dict[str, Any]) -> str:
    given = plan["parameters"]
    return {
        "ROLLBACK": "Roll back {service}",
        "RESTART": "Restart {service}",
        "SCALE": "Scale {service} to {replicas} replicas",
        "SET_CONFIG": "Set {name} of {service} to {value}",
    }[plan["action"]].format(service=plan["service"], **given)
