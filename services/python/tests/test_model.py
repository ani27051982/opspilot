# Author: Animesh Kumar Dubey
import runpy
import threading
import time

import httpx
import pytest
import redis
import uvicorn
from fastapi.testclient import TestClient

from app import reference
from app.answers import NextStep, Triage
from app.model import Budget, GatewayModel
from app.resilience import Unavailable

FAILING = {"id": "E1", "code": "ERRORS_UP", "kind": "signal", "service": "shop", "at": None}
QUESTION = {
    "incident": {"service": "shop"},
    "service": {"tier": 1},
    "facts": [FAILING | {"text": "20% of the requests fail"}],
}


@pytest.fixture
def server():
    """The stand-in as it runs, on a port of its own."""
    runs = uvicorn.Server(uvicorn.Config(reference.create_app(), host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=runs.run)
    thread.start()
    while not runs.started:
        time.sleep(0.01)
    port = runs.servers[0].sockets[0].getsockname()[1]
    with httpx.Client(base_url=f"http://127.0.0.1:{port}") as client:
        yield client
    runs.should_exit = True
    thread.join()


@pytest.fixture
def store(redis_url):
    client = redis.Redis.from_url(redis_url)
    client.flushall()
    return client


@pytest.fixture
def model(server, store):
    return GatewayModel(f"{server.base_url}/v1/", Budget(store, 1000), server, open_for=60)


def ask(model, left=30.0):
    return model.ask("northwind", "You are the triage agent.", QUESTION, Triage, left)


def calls(server):
    return server.get("/calls").json()


def test_the_first_model_answers_and_its_tokens_are_counted(server, store, model):
    said = ask(model)
    assert (said.severity, said.kind, said.evidence) == ("SEV1", "ERRORS", ["E1"])
    assert calls(server) == {"agent-primary": 1}
    [key] = store.keys("tokens:northwind:*")
    assert int(store.get(key)) > 100 and store.ttl(key) > 3600


def test_the_second_model_takes_over_and_the_first_one_rests(server, model):
    server.post("/control/agent-primary", json={"status": 503})
    for _ in range(5):
        assert ask(model).severity == "SEV1"
    assert calls(server) == {"agent-primary": 3, "agent-backup": 5}, "after 3 failures nobody asks it any more"
    assert model.guards["agent-primary"].open and not model.guards["agent-backup"].open


def test_nonsense_is_asked_for_once_more(server, model):
    server.post("/control/agent-primary", json={"nonsense": True})
    assert ask(model).severity == "SEV1"
    assert calls(server) == {"agent-primary": 2, "agent-backup": 1}
    server.post("/control/agent-backup", json={"nonsense": True})
    with pytest.raises(Unavailable, match="agent-backup did not answer in the asked form"):
        ask(model)


def test_no_model_and_no_time_are_failures(server, model):
    for name in ("agent-primary", "agent-backup"):
        server.post(f"/control/{name}", json={"status": 500})
    with pytest.raises(Unavailable, match="agent-backup failed"):
        ask(model)
    with pytest.raises(Unavailable, match="no time left"):
        ask(model, left=0.5)


def test_the_budget_of_an_hour_ends(model):
    model.budget.per_hour = 1
    ask(model)
    with pytest.raises(Unavailable, match="budget"):
        ask(model)
    model.budget.clock = lambda: 9_999_999_999
    ask(model)


def test_without_redis_nothing_is_counted_and_all_goes_on(server):
    model = GatewayModel(f"{server.base_url}/v1", Budget.connect("redis://127.0.0.1:9", 1), server)
    assert ask(model).severity == "SEV1"
    assert ask(model).severity == "SEV1"


def test_an_empty_answer_without_usage_is_no_answer(store):
    empty = httpx.MockTransport(lambda _: httpx.Response(200, json={"choices": [{"message": {"content": None}}]}))
    model = GatewayModel("http://gateway/v1", Budget(store, 1000), httpx.Client(transport=empty))
    with pytest.raises(Unavailable, match="asked form"):
        ask(model)


def test_zero_characters_are_left_out(store):
    text = '{"next": "runbook", "why": "a\\u0000b"}'
    answers = httpx.MockTransport(lambda _: httpx.Response(200, json={"choices": [{"message": {"content": text}}]}))
    model = GatewayModel("http://gateway/v1", Budget(store, 1000), httpx.Client(transport=answers))
    assert model.ask("northwind", "x", {}, NextStep, 30).why == "ab"


def test_the_stand_in_knows_only_the_agents(server):
    assert server.get("/health").json() == {"status": "ok"}
    hello = [{"role": "system", "content": "Hi"}, {"role": "user", "content": "{}"}]
    assert server.post("/v1/chat/completions", json={"model": "m", "messages": hello}).status_code == 400
    assert NextStep(next="runbook", why="x").next == "runbook"


def test_the_stand_in_starts_as_a_server(monkeypatch):
    started = {}
    monkeypatch.setenv("REFERENCE_DELAY_SECONDS", "0.01")
    monkeypatch.setattr(reference.uvicorn, "run", lambda app, **options: started.update(options, app=app))
    runpy.run_path(reference.__file__, run_name="__main__")
    assert started["port"] == 8000
    with TestClient(started["app"]) as client:
        assert client.get("/calls").json() == {}
