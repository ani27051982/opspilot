# Author: Animesh Kumar Dubey
import base64
import json
import runpy
import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.rsa import generate_private_key
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_der_private_key
from fastapi.testclient import TestClient

from app import main
from app.signing import CommandKey, new_keys

KEYS = new_keys()
PRIVATE = load_der_private_key(base64.b64decode(KEYS["private"]), None)


def signed(method, path, body=b"", at=None):
    at = str(int(time.time()) if at is None else at)
    signature = PRIVATE.sign(f"{at}.{method}.{path}.".encode() + body)
    return {
        "X-Signed-At": at,
        "X-Signature": base64.b64encode(signature).decode(),
        "Content-Type": "application/json",
    }


class Caller:
    def __init__(self, http):
        self.http = http

    def __call__(self, method, path, content=None):
        body = b"" if content is None else json.dumps(content).encode()
        return self.http.request(method, path, content=body, headers=signed(method, path, body))


@pytest.fixture
def settings(tmp_path):
    return {
        "COMMAND_PUBLIC_KEY": KEYS["public"], "DATA": str(tmp_path), "PLATFORM_URL": "http://127.0.0.1:9",
        "TELEMETRY_URL": "http://127.0.0.1:9", "SOURCE_SECRET": "s", "CONTROL_ENABLED": "true",
        "TICK_SECONDS": "1000",
    }  # fmt: skip


@pytest.fixture
def http(settings):
    with TestClient(main.create_app(settings)) as http:
        yield http


@pytest.fixture
def call(http):
    return Caller(http)


def command(id="cmd-00001", **changes):
    return {
        "commandId": id, "changeId": "ch-1", "action": "SCALE", "service": "web-edge", "parameters": {"replicas": 9},
        "approvedBy": ["asha"], "expiresAt": (datetime.now(UTC) + timedelta(minutes=5)).isoformat(),
    } | changes  # fmt: skip


def test_only_the_platform_may_ask(http):
    assert http.get("/health").json() == {"status": "ok"}
    path, body = "/v1/commands", json.dumps(command()).encode()
    good = signed("POST", path, body)
    for headers in (
        {},
        signed("GET", path, body),
        signed("POST", "/v1/simulations", body),
        signed("POST", path, body + b" "),
        signed("POST", path, body, int(time.time()) - 120),
        good | {"X-Signature": "!"},
        good | {"X-Signed-At": "soon"},
    ):
        assert http.post(path, content=body, headers=headers).status_code == 401
    assert http.post(path, content=body, headers=good).json()["status"] == "DONE"


def test_the_key_has_to_be_of_the_right_kind():
    rsa = generate_private_key(65537, 2048).public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    with pytest.raises(ValueError, match="Ed25519"):
        CommandKey(base64.b64encode(rsa).decode())


def test_simulate_run_look_and_undo(call):
    before = call("GET", "/v1/services/web-edge").json()
    assert before["healthy"] and before["replicas"] == 6
    assert call("GET", "/v1/services/billing").status_code == 404
    wanted = {"action": "SCALE", "service": "web-edge", "parameters": {"replicas": 9}}
    assert call("POST", "/v1/simulations", wanted).json()["helps"]
    refused = call("POST", "/v1/simulations", wanted | {"action": "DROP"})
    assert (refused.status_code, refused.json()["detail"]) == (422, "DROP is not an allowed action")
    assert call("GET", "/v1/commands/cmd-00001").status_code == 404
    assert call("POST", "/v1/commands", command()).json()["after"]["replicas"] == 9
    assert call("GET", "/v1/commands/cmd-00001").json()["status"] == "DONE"
    assert call("POST", "/v1/commands/cmd-00001/undo").json()["status"] == "UNDONE"
    assert call("GET", "/v1/services/web-edge").json()["replicas"] == 6
    assert call("POST", "/v1/commands", command(approvedBy=[])).status_code == 422


def test_everything_can_be_put_right_at_once(call, http):
    assert http.post("/control/faults", json={"kind": "BAD_DEPLOY"}).status_code == 201
    assert not call("GET", "/v1/services/checkout-api").json()["healthy"]
    assert http.post("/control/calm").status_code == 204
    after = call("GET", "/v1/services/checkout-api").json()
    assert after["healthy"] and after["version"] == "v2.18.3"
    told = [change.version for change, _ in http.app.state.driver.monitoring.changes]
    assert told == ["v2.18.4", "v2.18.3"], "the platform hears of the way back too"


def test_it_misbehaves_when_told(call, http):
    told = {"lose_answers": 1, "fail_undos": 1, "delay_seconds": 0.01}
    assert http.post("/control/misbehaviour", json=told).json() == told
    assert call("POST", "/v1/commands", command()).status_code == 504
    assert call("GET", "/v1/commands/cmd-00001").json()["status"] == "DONE"
    assert call("POST", "/v1/commands/cmd-00001/undo").status_code == 503
    assert call("POST", "/v1/commands/cmd-00001/undo").json()["status"] == "UNDONE"
    assert http.post("/control/faults", json={"kind": "FIRE"}).status_code == 404
    assert http.post("/control/faults", json={"kind": "BAD_DEPLOY"}).status_code == 201
    assert not http.get("/control/estate").json()["checkout-api"]["healthy"]


def test_the_controls_are_off_unless_asked_for(settings):
    del settings["CONTROL_ENABLED"]
    with TestClient(main.create_app(settings)) as http:
        assert http.get("/control/estate").status_code == 404


def test_the_kubernetes_target_has_no_made_up_estate(settings, monkeypatch):
    class Away:
        def services(self):
            raise httpx.ConnectError("no cluster")

        facts = health = services

    monkeypatch.setattr(main.kubernetes, "in_cluster", lambda *_: Away())
    app = main.create_app(settings | {"SANDBOX_TARGET": "kubernetes", "SANDBOX_NAMESPACE": "sandbox"})
    assert app.state.driver is None
    with TestClient(app) as http:
        assert http.post("/control/faults", json={"kind": "BAD_DEPLOY"}).status_code == 404
        assert http.post("/control/calm").status_code == 204
        assert Caller(http)("GET", "/v1/services/shop").status_code == 503


def test_time_passes_and_faults_come_one_at_a_time(settings):
    driver = main.create_app(settings).state.driver
    now = [1000.0]
    driver.clock = driver.monitoring.clock = lambda: now[0]
    driver.fault_every, driver.next_fault, driver.tick = 60, 1000, 1
    sent = []
    driver.emitter.send = lambda estate, at: sent.append(at)
    driver.round()
    started = [driver.kinds[-1]]
    assert started == ["BAD_DEPLOY"]
    now[0] = 1060
    driver.round()
    assert driver.kinds[-1] == "BAD_DEPLOY", "the last one is not repaired yet"
    driver.estate.services["checkout-api"].version = "v2.18.3"
    now[0] = 1120
    driver.round()
    assert driver.kinds[-1] == "POOL_EXHAUSTED"
    driver.break_something("TRAFFIC_SPIKE")
    assert sent == [1000, 1060, 1120]


def test_it_starts_with_an_ordinary_past(settings):
    driver = main.create_app(settings).state.driver
    driver.clock = lambda: 10_000.0
    sent = []

    def send(_, at):
        if not sent:
            sent.append("away")
            raise httpx.ConnectError("not yet")
        sent.append(at)

    driver.emitter.send = send
    driver.remember(minutes=2, wait=0.001)
    assert sent == ["away", 9880.0, 9910.0, 9940.0, 9970.0]


def test_a_failed_round_is_not_the_last(settings, caplog):
    driver = main.create_app(settings).state.driver
    driver.tick, rounds = 0.001, []

    def advance(_):
        rounds.append(1)
        if len(rounds) == 1:
            raise RuntimeError("odd")
        driver.stop.set()

    driver.estate.advance = advance
    driver.run()
    assert len(rounds) == 2
    assert "A round of the estate failed" in caplog.text
    assert "did not take the telemetry" in caplog.text


def test_new_keys_fit_together(capsys):
    runpy.run_module("app.signing", run_name="__main__")
    keys = json.loads(capsys.readouterr().out)
    private = load_der_private_key(base64.b64decode(keys["private"]), None)
    at = str(int(time.time()))
    signature = base64.b64encode(private.sign(f"{at}.GET./x.".encode())).decode()
    assert CommandKey(keys["public"]).signed(at, signature, "GET", "/x", b"")
