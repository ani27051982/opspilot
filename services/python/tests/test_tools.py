# Author: Animesh Kumar Dubey
"""The tools in one process, then as a server with sign-in, as the agents use it."""

import asyncio
import runpy
import threading
import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import uvicorn
from mcp import Client
from psycopg.errors import ReadOnlySqlTransaction
from starlette.applications import Starlette

from app import database, tools
from app.anomaly import AnomalyModel, Watch
from app.config import Settings
from app.knowledge import PgKnowledge, seeds
from app.resilience import Unavailable
from app.security import ServiceToken
from app.tool_client import Tools
from tests.conftest import observe
from tests.test_dependencies import service


@pytest.fixture
def server(store, graph, pool, tenant):
    knowledge = PgKnowledge(pool)
    knowledge.add(seeds())
    graph.put(tenant, service("edge", "shop", tier=1))
    graph.put(tenant, service("shop", "db"))
    observe(store, tenant, "shop", {"error_rate": 0.2})
    now = datetime.now(UTC)
    store.add("change", [["c1", tenant, "shop", "DEPLOY", now - timedelta(minutes=9), "v2", "v1", "prices", "ci"]])
    store.add("log", [[tenant, "shop", "v2", now, "ERROR", "timeout after 7 ms"]])
    store.add("span", [[tenant, "t", "a", "", "edge", now, 5, False], [tenant, "t", "b", "a", "shop", now, 5, True]])
    return tools.create_server(store, graph, knowledge, Watch(store, AnomalyModel.load()))


def test_every_tool_answers_and_only_reads(server, tenant):
    ask = Tools(server)
    assert ask("service_profile", tenant, service="shop")["profile"]["calledBy"] == ["edge"]
    assert ask("service_profile", tenant, service="moon")["profile"] is None
    signals = {line["name"]: line for line in ask("signal_summary", tenant, service="shop")["signals"]}
    assert signals["error_rate"]["now"] > 0.1
    assert ask("anomaly_score", tenant, service="shop")["verdict"]["score"] > 1
    assert ask("anomaly_score", tenant, service="moon") == {"model": "anomaly:1", "verdict": None}
    [change] = ask("recent_changes", tenant, services=["shop"], minutes=60)["changes"]
    assert (change["version"], change["previous_version"]) == ("v2", "v1")
    assert ask("recent_changes", tenant, services=["shop"], minutes=5)["changes"] == []
    assert ask("log_complaints", tenant, service="shop")["complaints"][0]["times"] == 1
    assert ask("calls_of", tenant, service="edge")["calls"][0]["failing"] == 1
    assert [line["service"] for line in ask("impact_of", tenant, service="shop")["impact"]] == ["edge"]
    found = ask("search_runbooks", tenant, text="errors began after a deployment")["found"]
    assert found[0]["id"].startswith("RB-01")
    assert ask("similar_incidents", tenant, text="errors")["found"] == []

    async def listed():
        async with Client(server) as client:
            return (await client.list_tools()).tools

    offered = asyncio.run(listed())
    assert len(offered) == 9
    assert all(tool.annotations.read_only_hint and not tool.annotations.destructive_hint for tool in offered)


def test_a_tool_that_fails_is_asked_again_and_then_rests(server, tenant):
    ask = Tools(server, open_for=60)
    for _ in range(2):
        with pytest.raises(Unavailable, match="dance"):
            ask("dance", tenant)
    with pytest.raises(Unavailable):
        ask("dance", tenant)
    assert ask.guard.open
    with pytest.raises(Unavailable, match="resting"):
        ask("impact_of", tenant, service="shop")


def test_one_slow_look_at_the_keys_does_not_stop_the_others():
    class Slow:
        def verdict(self, _):
            time.sleep(1)
            return 401, "no"

    async def ask():
        app = Starlette()
        app.add_middleware(tools.SignedIn, auth=Slow())
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://t") as http:
            began = time.monotonic()
            waiting = asyncio.create_task(http.get("/mcp"))
            await asyncio.sleep(0.05)
            assert (await http.get("/health")).status_code == 200
            return time.monotonic() - began, (await waiting).status_code

    took, status = asyncio.run(ask())
    assert took < 0.5 and status == 401


def test_the_tools_cannot_write_to_the_database(pool, database_url):
    with database.connect(database_url, only_reads=True) as reader:
        store = PgKnowledge(reader)
        assert store.search("northwind", "errors", ["runbook"], 1) == []
        with pytest.raises(ReadOnlySqlTransaction):
            store.add(seeds())


def test_as_a_server_with_sign_in(clickhouse_url, neo4j_url, database_url, pool, sign_in, monkeypatch, tenant, graph):
    settings = Settings.read({
        "CLICKHOUSE_URL": clickhouse_url, "NEO4J_URL": neo4j_url, "NEO4J_PASSWORD": "test-only-1",
        "DATABASE_URL": database_url, "OIDC_JWK_SET_URI": sign_in.url, "OIDC_ISSUER_URI": "https://issuer",
    })  # fmt: skip
    graph.put(tenant, service("edge", "shop"))
    monkeypatch.setattr(Settings, "read", lambda: settings)
    kept = {}
    opened, connect = [], database.connect
    monkeypatch.setattr(database, "connect", lambda *url, **how: opened.append(how) or connect(*url, **how))
    monkeypatch.setattr(tools.uvicorn, "run", lambda app, **options: kept.update(options, app=app))
    runpy.run_path(tools.__file__, run_name="__main__")
    assert kept["port"] == 8003 and opened == [{"only_reads": True}]
    monkeypatch.undo()

    runs = uvicorn.Server(uvicorn.Config(kept["app"], host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=runs.run)
    thread.start()
    while not runs.started:
        time.sleep(0.01)
    url = f"http://127.0.0.1:{runs.servers[0].sockets[0].getsockname()[1]}"
    try:
        assert httpx.get(f"{url}/health").json() == {"status": "ok"}
        assert httpx.post(f"{url}/mcp", json={}).status_code == 401
        weak = {"Authorization": f"Bearer {sign_in.token(realm_access={'roles': ['viewer']})}"}
        assert httpx.post(f"{url}/mcp", json={}, headers=weak).status_code == 403
        token = ServiceToken(sign_in.url, "worker", "secret")
        ask = Tools(f"{url}/mcp", token)
        asked = sign_in.asked
        for _ in range(3):
            assert ask("service_profile", tenant, service="edge")["profile"]["calls"] == ["shop"]
        assert sign_in.asked == asked + 1, "one token serves many calls"
        with pytest.raises(Unavailable):
            Tools(f"{url}/mcp")("service_profile", tenant, service="edge")
    finally:
        runs.should_exit = True
        thread.join()
