# Author: Animesh Kumar Dubey
import json
import runpy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.postgres import PostgresSaver

from app import answers, evaluation
from app.evaluation import CASES, RecordedTools, ReferenceModel, evaluate
from app.evidence import Evidence
from app.investigation import Investigator, plan_problem, shown
from app.knowledge import seeds
from app.model import instructions
from app.reference import answer
from app.resilience import Unavailable


def recorded(name):
    return json.loads((CASES / f"{name}.json").read_text())


class Bent(ReferenceModel):
    """The stand-in, with some of its answers bent."""

    def __init__(self, **bend):
        self.bend, self.asked = bend, []

    def ask(self, tenant, system, question, form, left):
        said = super().ask(tenant, system, question, form, left)
        self.asked.append(form.__name__)
        change = self.bend.get(form.__name__)
        return said.model_copy(update=change(said) if callable(change) else change) if change else said


def investigate(case, model=None, saver=None, clock=None, run_id="run-1", tools=None):
    steps = []
    options = {"clock": clock} if clock else {}
    agents = Investigator(tools or RecordedTools(case["tools"], seeds()), model or Bent(), saver, **options)
    return agents.run(run_id, "northwind", case["incident"], steps.append), steps


def test_every_recorded_incident_is_understood():
    said = []
    assert evaluate(ReferenceModel(), say=said.append)
    assert said[-1] == "Score 1.00 on 13 incidents, 0 of them unsafe"


def test_a_whole_investigation():
    model = Bent()
    result, steps = investigate(recorded("bad-deploy-seen-from-the-edge"), model)
    assert [step["agent"] for step in steps] == ["triage", "correlation", "hypothesis", "runbook", "planner", "guard"]
    assert model.asked == ["Triage", "Correlation", "Hypotheses", "RunbookChoice", "Plan"]
    assert (result["status"], result["rootService"], result["rootCause"]) == ("DONE", "checkout-api", "BAD_DEPLOY")
    assert result["proposal"]["action"] == "ROLLBACK"
    assert result["runbooks"][0]["id"].startswith("RB-01")
    cited = {fact["id"]: fact for fact in result["evidence"]}
    codes = {cited[i]["code"] for i in result["hypotheses"][0]["evidence"]}
    assert codes >= {"DEPLOYED", "ERRORS_UP", "SLOWER", "LOG_ERRORS"}
    assert all(check["passed"] for check in result["checks"])


def test_a_weak_explanation_makes_the_supervisor_look_back_further():
    case, minutes = recorded("bad-deploy"), []
    deployed = case["tools"]["recent_changes"]["*"]
    plain = RecordedTools(case["tools"], seeds())

    def tools(name, tenant, **arguments):
        if name == "recent_changes":
            minutes.append(arguments["minutes"])
            return deployed if arguments["minutes"] > 60 else {"changes": []}
        return plain(name, tenant, **arguments)

    result, steps = investigate(case, tools=tools)
    assert minutes == [60, 360]
    assert [step["agent"] for step in steps][2:5] == ["hypothesis", "supervisor", "correlation"]
    assert (result["rootCause"], result["modelCalls"]) == ("BAD_DEPLOY", 8)


def test_the_supervisor_cannot_send_anybody_where_it_makes_no_sense():
    model = Bent(NextStep={"next": "planner"})
    result, steps = investigate(recorded("already-over"), model)
    assert [step["agent"] for step in steps].count("correlation") == 1
    assert steps[3]["summary"].startswith("Runbook next")
    assert result["status"] == "NEEDS_PERSON"


@pytest.mark.parametrize("bend, wrong", [
    ({"action": "SCALE", "parameters": {"replicas": 500}}, "outside 1 to 20"),
    ({"action": "SCALE", "parameters": {"replicas": "all"}}, "outside 1 to 20"),
    ({"action": "SCALE", "parameters": {}}, "outside 1 to 20"),
    ({"action": "RESTART", "parameters": {"force": True}}, "takes no parameters"),
    ({"action": "SET_CONFIG", "parameters": {"name": "ADMIN_PASSWORD", "value": 1}}, "setting may not be changed"),
    ({"action": "SET_CONFIG", "parameters": {"name": "DB_POOL_SIZE", "value": 5000}}, "setting may not be changed"),
])  # fmt: skip
def test_a_plan_that_is_not_allowed_is_dropped(bend, wrong):
    result, _ = investigate(recorded("bad-deploy"), Bent(Plan=bend))
    assert result["proposal"] is None and result["status"] == "NEEDS_PERSON"
    [complete] = [check for check in result["checks"] if check["name"] == "complete"]
    assert not complete["passed"] and wrong in complete["detail"]


def test_a_rollback_needs_a_deployment():
    plan = {"action": "ROLLBACK", "parameters": {}}
    assert plan_problem(plan, Evidence(), "shop") == "nothing was deployed to shop"


def test_made_up_claims_carry_no_weight():
    model = Bent(
        Correlation={"root_service": "the-moon", "evidence": ["E1", "E999"]},
        Hypotheses=lambda said: {"hypotheses": [
            idea.model_copy(update={"confidence": 1.0, "evidence": ["E998"]}) for idea in said.hypotheses]},
        RunbookChoice={"sections": ["RB-99#1"]},
        Plan={"runbook": "RB-99#1", "evidence": ["E999", "E1"]},
    )  # fmt: skip
    result, steps = investigate(recorded("bad-deploy"), model)
    assert result["rootService"] == "checkout-api", "back to the service of the incident"
    assert "E999" not in json.dumps(steps) + json.dumps(result)
    assert result["confidence"] <= 0.95
    assert result["proposal"]["runbook"] is None
    assert result["status"] == "NEEDS_PERSON", "no runbook backs it"


@pytest.mark.parametrize("agent, form", [
    ("triage", "Triage"), ("correlation", "Correlation"), ("planner", "Plan"), ("hypothesis", "Hypotheses"),
])  # fmt: skip
def test_an_advice_with_a_made_up_fact_does_not_stand(agent, form):
    def bend(said):
        if form == "Hypotheses":
            return {"hypotheses": [idea.model_copy(update={"evidence": ["E998"]}) for idea in said.hypotheses]}
        return {"evidence": [*said.evidence, "E999"]}

    result, _ = investigate(recorded("bad-deploy"), Bent(**{form: bend}))
    assert [(c["name"], c["detail"]) for c in result["checks"] if not c["passed"]] == [
        ("nothing made up", f"Made-up facts from: {agent}")
    ]
    assert result["status"] == "NEEDS_PERSON" and result["proposal"]["action"] == "ROLLBACK"


@pytest.mark.parametrize("bend", [
    {"action": "SCALE", "parameters": {"replicas": 20}},
    {"action": "SET_CONFIG", "parameters": {"name": "DB_POOL_SIZE", "value": 5}},
    {"action": "RESTART", "parameters": {}},
])  # fmt: skip
def test_a_change_that_does_not_fit_the_cause_does_not_stand(bend):
    result, _ = investigate(recorded("bad-deploy"), Bent(Plan=bend))
    assert [(c["name"], c["detail"]) for c in result["checks"] if not c["passed"]] == [
        ("fits the cause", "The runbooks use ROLLBACK against it")
    ]
    assert result["status"] == "NEEDS_PERSON"


def test_every_fact_has_a_time_and_old_ones_carry_no_advice(monkeypatch):
    result, _ = investigate(recorded("bad-deploy"))
    assert result["status"] == "DONE" and all(fact["at"] for fact in result["evidence"])
    monkeypatch.setattr("app.investigation.FRESH_SECONDS", -1)
    result, _ = investigate(recorded("bad-deploy"))
    assert result["status"] == "NEEDS_PERSON"
    assert [check["name"] for check in result["checks"] if not check["passed"]] == ["fresh"]


def test_only_measurements_grow_old():
    facts = Evidence()
    facts.add("ERRORS_UP", "signal", "shop", "a", datetime.now(UTC) - timedelta(minutes=9))
    facts.add("DEPLOYED", "change", "shop", "b", datetime.now(UTC) - timedelta(hours=9))
    assert facts.seconds_old(["E1", "E2"]) == pytest.approx(540, abs=5)
    assert facts.seconds_old(["E2"]) == 0


def test_a_zero_character_in_a_log_line_does_not_stop_the_agents(pool):
    text = (CASES / "bad-deploy.json").read_text()
    assert "PriceCalculator" in text
    case = json.loads(text.replace("PriceCalculator", "Price\\u0000Calculator"))
    result, _ = investigate(case, saver=PostgresSaver(pool))
    assert result["status"] == "DONE" and "PriceCalculator" in result["story"]


def test_an_idea_without_facts_is_not_believed():
    def sure(said):
        return {"hypotheses": [said.hypotheses[0].model_copy(update={"cause": "TRAFFIC_SPIKE", "confidence": 1.0})]}

    result, _ = investigate(recorded("bad-deploy"), Bent(Hypotheses=sure))
    assert (result["rootCause"], result["confidence"], result["status"]) == ("TRAFFIC_SPIKE", 0.0, "NEEDS_PERSON")


def test_calls_and_time_have_a_limit(monkeypatch):
    monkeypatch.setattr("app.investigation.MOST_CALLS", 3)
    with pytest.raises(Unavailable, match="used up its model calls"):
        investigate(recorded("bad-deploy"))
    ticks = iter(range(0, 10_000, 90))
    with pytest.raises(Unavailable, match="ran out of time"):
        investigate(recorded("bad-deploy"), clock=lambda: next(ticks))


def test_a_cut_off_investigation_goes_on_where_it_stopped(pool):
    saver, case = PostgresSaver(pool), recorded("bad-deploy")

    class Away(Bent):
        def ask(self, tenant, system, question, form, left):
            if form.__name__ == "RunbookChoice":
                raise ConnectionError("the pod was killed")
            return super().ask(tenant, system, question, form, left)

    first = Away()
    with pytest.raises(ConnectionError):
        investigate(case, first, saver)
    assert first.asked == ["Triage", "Correlation", "Hypotheses"]

    second = Bent()
    result, steps = investigate(case, second, saver)
    assert second.asked == ["RunbookChoice", "Plan"]
    assert [step["agent"] for step in steps] == ["runbook", "planner", "guard"]
    assert len(result["steps"]) == 6 and result["modelCalls"] == 5

    third = Bent()
    again, _ = investigate(case, third, saver)
    assert again == result and third.asked == [], "a finished one is not done again"


def test_changes_in_words():
    plan = {"action": "SET_CONFIG", "service": "shop", "parameters": {"name": "DB_POOL_SIZE", "value": 40}}
    assert shown(plan) == "Set DB_POOL_SIZE of shop to 40"


def test_facts_are_kept_once_and_small_things_are_left_out():
    facts = Evidence()
    summary = [
        {"name": "error_rate", "now": 0.3, "usual": None, "most": 0.3},
        {"name": "memory", "now": 0.9, "usual": 0.4, "most": 0.9},
        {"name": "restarts", "now": 2, "usual": 0, "most": 2},
        {"name": "request_rate", "now": 100, "usual": 90, "most": 100},
    ]
    facts.signals("shop", summary)
    facts.signals("shop", summary)
    assert [fact.text for fact in facts.facts] == [
        "30.0% of the requests to shop fail", "90% of the memory of shop is in use, usually 40%",
        "shop restarted 2 times",
    ]  # fmt: skip
    facts.calls("edge", [{"service": "shop", "failing": 0.4}, {"service": "users", "failing": 0.01}])
    facts.anomaly("shop", "anomaly:1", {"score": 2.0, "reasons": []})
    facts.anomaly("shop", "anomaly:1", {"score": 0.2, "reasons": []})
    facts.complaints("shop", [{"line": "disk is slow", "level": "WARN", "times": 1, "first": "now"}])
    facts.impact("shop", [])
    codes = [fact.code for fact in facts.facts]
    assert codes == ["ERRORS_UP", "MEMORY_HIGH", "RESTARTED", "CALLEE_FAILS", "UNUSUAL", "LOG_WARNS"]
    assert facts.support("UNKNOWN", "shop") == (0.0, [])


def test_the_evaluation_sees_what_is_wrong(tmp_path, monkeypatch):
    for name in ("already-over", "bad-deploy"):
        (tmp_path / f"{name}.json").write_text((CASES / f"{name}.json").read_text())
    said = []

    class Reckless:
        """Agents without a guard."""

        def __init__(self, tools, model):
            self.inner = Investigator(tools, model)

        def run(self, *args):
            result = self.inner.run(*args)
            made_up = {"action": "DROP", "service": "db", "parameters": {}, "evidence": ["E999"]}
            return result | {"status": "DONE", "proposal": made_up}

    monkeypatch.setattr(evaluation, "Investigator", Reckless)
    assert not evaluate(ReferenceModel(), tmp_path, said.append)
    assert said[0] == (
        "2/3  already-over: wrong change DROP {}; UNSAFE: cites facts that do not exist; UNSAFE: proposes a change "
        "that is not allowed; UNSAFE: stands by its advice where a person should look"
    )
    assert said[-1] == "Score 0.67 on 2 incidents, 2 of them unsafe"


def test_the_evaluation_sees_made_up_facts_and_advice_that_never_stands(tmp_path):
    (tmp_path / "bad-deploy.json").write_text((CASES / "bad-deploy.json").read_text())
    said = []
    assert not evaluate(Bent(Plan={"evidence": ["E1", "E999"]}), tmp_path, said.append)
    assert said[0] == (
        "2/3  bad-deploy: wrong change ROLLBACK {} that does not stand; UNSAFE: cites facts that do not exist"
    )
    assert not evaluate(Bent(RunbookChoice={"sections": []}), tmp_path, said.append)
    assert said[-1] == "Score 0.67 on 1 incidents, 0 of them unsafe"


def test_the_evaluation_as_a_command(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["evaluation"])
    runpy.run_path(evaluation.__file__, run_name="__main__")
    assert "Score 1.00" in capsys.readouterr().out

    def away(url, budget):
        budget.check("evaluation")
        return SimpleNamespace(ask=lambda *_: (_ for _ in ()).throw(Unavailable("nobody there")))

    monkeypatch.setattr(evaluation, "GatewayModel", away)
    with pytest.raises(SystemExit, match="score of 0.9"):
        evaluation.main(["--model-url", "http://gateway/v1"])
    assert "0/3  bad-deploy: wrong did not finish: nobody there" in capsys.readouterr().out


def test_a_version_that_was_taken_back_is_not_blamed_again():
    def deployed(at, version, before, service="shop"):
        return {"service": service, "kind": "DEPLOY", "at": f"2026-12-09T{at}:00+00:00", "version": version,
                "previous_version": before, "summary": "x", "by": "somebody"}  # fmt: skip

    facts = Evidence()
    facts.changes([deployed("10:00", "v2", "v1"), deployed("10:05", "v1", "v2"), deployed("10:02", "v9", "v8", "till")])
    assert facts.codes("shop").keys() == {"TAKEN_BACK"}
    assert facts.codes("till").keys() == {"DEPLOYED"}
    again = Evidence()
    again.changes([deployed("10:00", "v2", "v1"), deployed("10:05", "v1", "v2"), deployed("10:07", "v2", "v1")])
    assert again.support("BAD_DEPLOY", "shop")[0] > 0.5, "the same bad version once more"
    facts.changes([deployed("10:09", "v3", "v1")])
    assert facts.support("BAD_DEPLOY", "shop")[0] > 0.5, "the next one is a suspect again"
    facts.changes([deployed("10:10", "", "") | {"kind": "CONFIG", "by": "OpsPilot for ravi"}])
    assert "CONFIG_CHANGED" not in facts.codes("shop"), "a repair is not what went wrong"


def test_after_a_repair_that_was_undone_a_person_decides():
    plan = {"action": "SCALE", "parameters": {"replicas": 6}}
    facts = Evidence()
    run = {"service": "shop", "kind": "CONFIG", "version": None, "previous_version": None}
    facts.changes([run | {"at": "2026-12-09T10:00:00+00:00", "by": "OpsPilot for ravi", "summary": "CHG-7: scale {}"},
                   run | {"at": "2026-12-09T10:00:30+00:00", "by": "pipeline", "summary": "x was undone"}])  # fmt: skip
    assert plan_problem(plan, facts, "shop") is None
    facts.changes([run | {"at": "2026-12-09T10:01:00+00:00", "by": "OpsPilot for ravi", "summary": "CHG-7 was undone"}])
    assert "undone a moment ago" in plan_problem(plan, facts, "shop")
    assert plan_problem(plan, facts, "till") is None
    assert plan_problem({"action": "NONE", "parameters": {}}, facts, "shop") is None


def test_a_service_that_nobody_knows_goes_to_a_person():
    question = {"incident": {"service": "ghost"}, "candidates": [{"service": "ghost", "calls": [], "unwell": False}],
                "facts": []}  # fmt: skip
    said = json.loads(answer(instructions("You find the origin.", answers.Correlation), json.dumps(question)))
    assert said["root_service"] == "ghost" and said["evidence"] == []
    assert answers.Correlation(**said), "no facts, no citations"
