# Author: Animesh Kumar Dubey
from datetime import UTC, date, datetime

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import Settings
from app.knowledge import PineconeKnowledge
from app.lakehouse import DeltaFolder
from app.security import ServiceAuth
from tests.conftest import event, observe
from tests.test_dependencies import service


@pytest.fixture
def settings(clickhouse_url, neo4j_url, database_url, sign_in, tmp_path):
    return Settings.read({
        "CLICKHOUSE_URL": clickhouse_url, "NEO4J_URL": neo4j_url, "NEO4J_PASSWORD": "test-only-1",
        "DATABASE_URL": database_url, "OIDC_JWK_SET_URI": sign_in.url, "OIDC_ISSUER_URI": "https://issuer",
        "LAKEHOUSE_URL": str(tmp_path / "lake"),
    })  # fmt: skip


@pytest.fixture
def http(settings, sign_in):
    with TestClient(main.create_app(settings)) as client:
        client.headers["Authorization"] = f"Bearer {sign_in.token()}"
        yield client


def test_only_the_api_may_ask(http, sign_in):
    assert http.get("/health", headers={"Authorization": ""}).json() == {"status": "ok"}
    for headers, status in (
        ({"Authorization": ""}, 401),
        ({"Authorization": "Bearer nonsense"}, 401),
        ({"Authorization": f"Bearer {sign_in.token(aud='somebody')}"}, 401),
        ({"Authorization": f"Bearer {sign_in.token(realm_access=None)}"}, 403),
    ):
        assert http.get("/v1/models", headers=headers).status_code == status


def test_without_keys_nobody_gets_in(sign_in, monkeypatch):
    assert ServiceAuth("", "i", "a", "r").verdict("Bearer x")[0] == 503
    auth = ServiceAuth(sign_in.url, "https://issuer", "agent-service", "agent-caller")
    assert auth.verdict(f"Bearer {sign_in.token()}") == (200, "")

    def away(_):
        raise jwt.PyJWKClientConnectionError("no answer")

    monkeypatch.setattr(auth.keys, "get_signing_key_from_jwt", away)
    assert auth.verdict(f"Bearer {sign_in.token()}")[0] == 503


def test_the_evidence_of_a_service(http, store, tenant):
    observe(store, tenant, "shop", {"error_rate": 0.2})
    now = datetime.now(UTC)
    store.add("log", [[tenant, "shop", "v2", now, "ERROR", "timeout after 7 ms"]])
    store.add("change", [["c1", tenant, "shop", "DEPLOY", now, "v2", "v1", "prices", "ci"]])
    seen = http.get("/v1/evidence", params={"tenant": tenant, "service": "shop", "minutes": 30}).json()
    assert {line["name"] for line in seen["signals"]} >= {"error_rate", "cpu", "replicas"}
    assert len(seen["signals"][0]["points"]) > 100
    assert seen["changes"][0]["version"] == "v2" and seen["complaints"][0]["times"] == 1
    assert seen["anomaly"]["score"] > 1 and seen["anomaly"]["model"] == "anomaly:1"
    nothing = http.get("/v1/evidence", params={"tenant": tenant, "service": "moon"}).json()
    assert nothing["signals"] == [] and nothing["anomaly"] is None
    lines = http.get("/v1/logs", params={"tenant": tenant, "text": "TIMEOUT"}).json()["lines"]
    assert lines[0]["service"] == "shop"


def test_the_map_and_the_impact(http, graph, tenant):
    graph.put(tenant, service("edge", "shop"))
    assert http.get("/v1/map", params={"tenant": tenant}).json()["calls"] == [{"from": "edge", "to": "shop"}]
    impact = http.get("/v1/impact", params={"tenant": tenant, "service": "shop"}).json()["impact"]
    assert impact[0]["path"] == ["edge", "shop"]


def test_a_company_adds_its_own_runbook(http, tenant):
    book = {"title": "Purple alarm", "sections": [{"title": "Bell", "text": "Ring the purple bell twice."}]}
    saved = http.put("/v1/runbooks/RB-90", params={"tenant": tenant}, json=book)
    assert saved.json() == {"sections": [f"{tenant}/RB-90#1"]}
    found = http.get("/v1/runbooks", params={"tenant": tenant, "text": "purple bell"}).json()["sections"]
    assert found[0]["title"] == "Purple alarm: Bell"
    wrong = http.put("/v1/runbooks/RB-91", params={"tenant": tenant}, json=book | {"sections": []})
    assert wrong.status_code == 422 and wrong.json()["detail"].startswith("sections:")


def test_a_new_version_of_a_runbook_leaves_nothing_of_the_old_one(http, tenant):
    old = {"title": "Purple alarm", "sections": [{"title": "Bell", "text": "Ring the purple bell twice."},
                                                 {"title": "Horn", "text": "Blow the purple horn."}]}  # fmt: skip
    new = {"title": "Purple alarm", "sections": [{"title": "Bell", "text": "Never ring the purple bell."}]}
    for book in (old, new):
        assert http.put("/v1/runbooks/RB-92", params={"tenant": tenant}, json=book).status_code == 200
    found = http.get("/v1/runbooks", params={"tenant": tenant, "text": "purple horn"}).json()["sections"]
    assert [one["text"] for one in found if one["id"].startswith(tenant)] == ["Never ring the purple bell."]


def test_a_store_of_runbooks_that_is_away_is_a_503(settings, sign_in, tenant, monkeypatch):
    def away(_):
        raise httpx.ConnectError("no Pinecone")

    store = PineconeKnowledge("https://index", "key", httpx.Client(transport=httpx.MockTransport(away)))
    monkeypatch.setattr(main, "open_store", lambda *_: store)
    client = TestClient(main.create_app(settings), raise_server_exceptions=False)
    client.headers["Authorization"] = f"Bearer {sign_in.token()}"
    assert client.get("/v1/runbooks", params={"tenant": tenant, "text": "errors"}).status_code == 503


def test_the_report(http, settings, tenant):
    days = {"tenant": tenant, "from": "2026-12-01", "to": "2026-12-31"}
    assert http.get("/v1/reports/reliability", params=days).json()["services"] == []
    closed = {"service": "shop", "severity": "SEV1", "rootCause": "BAD_DEPLOY", "minutesOpen": 12, "alerts": 4}
    DeltaFolder(settings.env["LAKEHOUSE_URL"]).load([event("incident.closed", closed, tenant=tenant)])
    report = http.get("/v1/reports/reliability", params=days).json()
    assert report["services"][0] == {"service": "shop", "incidents": 1, "sev1": 1, "alerts": 4, "medianMinutes": 12.0,
                                     "longestMinutes": 12.0}  # fmt: skip
    assert http.get("/v1/reports/reliability", params=days | {"to": "2026-11-01"}).status_code == 422


def test_a_lakehouse_that_is_away_is_a_503(http, monkeypatch, tenant):
    def broken(*_):
        raise RuntimeError("no warehouse")

    monkeypatch.setattr(main, "reliability", broken)
    days = {"tenant": tenant, "from": str(date(2026, 12, 1)), "to": "2026-12-31"}
    answers = [http.get("/v1/reports/reliability", params=days) for _ in range(4)]
    assert {answer.status_code for answer in answers} == {503}
    assert "does not answer" in answers[0].json()["detail"]


def test_the_model_shows_how_it_was_tested(http):
    model = http.get("/v1/models").json()["anomaly"]
    assert model["falseAlarms"] < 0.01 and min(model["found"].values()) >= 0.95
