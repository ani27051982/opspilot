# Author: Animesh Kumar Dubey
"""What the end-to-end check, the load test and the failure tests share: signing in the way the
console does, calling the API through the gateway, and looking at the platform from the outside.

Standard library only, so it runs anywhere Python 3 does.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import http.cookiejar
import json
import re
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
REALM_FILE = ROOT / "infra/keycloak/opspilot-realm.json"
CONSOLE = "http://localhost:3000"
KEYCLOAK = "http://localhost:8084"
REDIRECT_URI = f"{CONSOLE}/"
CLIENT_ID = "opspilot-console"


class _StopAtConsole(urllib.request.HTTPRedirectHandler):
    """Follow Keycloak's own redirects, but stop at the console redirect that carries the code."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if newurl.startswith(REDIRECT_URI):
            raise _CodeRedirect(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _CodeRedirect(Exception):
    def __init__(self, location: str) -> None:
        super().__init__(location)
        self.location = location


class _BrowserCookiePolicy(http.cookiejar.DefaultCookiePolicy):
    """Browsers treat http://localhost as a secure context and send Secure cookies there."""

    def return_ok_secure(self, cookie, request):
        return urllib.parse.urlparse(request.get_full_url()).hostname == "localhost"


def realm_password(username: str) -> str:
    realm = json.loads(REALM_FILE.read_text(encoding="utf-8"))
    user = next(item for item in realm["users"] if item["username"] == username)
    return user["credentials"][0]["value"]


def sign_in(username: str, password: str | None = None) -> str:
    """The access token of a user of the local realm."""
    return browser_sign_in(username, password)["access_token"]


def browser_sign_in(username: str, password: str | None = None) -> dict:
    """Authorization Code flow with PKCE, like the browser. Returns all tokens."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    state = secrets.token_urlsafe(16)
    base = f"{KEYCLOAK}/realms/opspilot/protocol/openid-connect"
    cookies = http.cookiejar.CookieJar(_BrowserCookiePolicy())
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookies), _StopAtConsole())
    query = {
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": "openid",
        "state": state,
        "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
        "code_challenge_method": "S256",
    }
    page = opener.open(f"{base}/auth?{urllib.parse.urlencode(query)}", timeout=30).read().decode()
    match = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page)
    if not match:
        raise SystemExit("Keycloak did not show its login form")
    form = {
        "username": username,
        "password": password or realm_password(username),
        "credentialId": "",
    }
    try:
        action = html.unescape(match.group(1))
        opener.open(action, data=urllib.parse.urlencode(form).encode(), timeout=30)
        raise SystemExit(f"Sign-in as {username} did not redirect back to the console")
    except _CodeRedirect as redirect:
        params = urllib.parse.parse_qs(urllib.parse.urlparse(redirect.location).query)
    if params.get("state") != [state] or "code" not in params:
        raise SystemExit("The console redirect had no code or a wrong state")
    exchange = {
        "grant_type": "authorization_code",
        "client_id": CLIENT_ID,
        "code": params["code"][0],
        "redirect_uri": REDIRECT_URI,
        "code_verifier": verifier,
    }
    body = urllib.parse.urlencode(exchange).encode()
    with urllib.request.urlopen(f"{base}/token", data=body, timeout=30) as response:
        return json.loads(response.read())


def claims(token: str) -> dict:
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


class Answer:
    """Status, headers with lower-case names, and the body: JSON when it is JSON, or text."""

    def __init__(self, status: int, headers: Any, raw: bytes) -> None:
        self.status = status
        self.headers = {name.lower(): value for name, value in headers.items()}
        self.text = raw.decode("utf-8", "replace")
        try:
            self.body = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            self.body = {}

    def __getitem__(self, name: str) -> Any:
        return self.body[name]


def call(
    method: str,
    url: str,
    token: str | None = None,
    body: Any = None,
    headers: dict | None = None,
    timeout: float = 30,
) -> Answer:
    """Call any address. A path alone goes to the gateway."""
    url = f"{CONSOLE}{url}" if url.startswith("/") else url
    request = urllib.request.Request(url, method=method, headers=dict(headers or {}))
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    if body is not None:
        request.data = json.dumps(body).encode()
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return Answer(response.status, response.headers, response.read())
    except urllib.error.HTTPError as error:
        return Answer(error.code, error.headers, error.read())
    except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
        return Answer(0, {}, str(error).encode())


class Person:
    """Somebody who calls the API and signs in again when the token gets old."""

    def __init__(self, name: str) -> None:
        self.name, self.since, self._token = name, 0.0, ""

    @property
    def token(self) -> str:
        if time.time() - self.since > 200:  # Tokens live for five minutes.
            self._token = sign_in(self.name)
            self.since = time.time()
        return self._token

    def get(self, path: str, **more: Any) -> Answer:
        return call("GET", f"/api/v1{path}", self.token, **more)

    def post(self, path: str, body: Any = None, **more: Any) -> Answer:
        return call("POST", f"/api/v1{path}", self.token, body, **more)

    def put(self, path: str, body: Any = None, **more: Any) -> Answer:
        return call("PUT", f"/api/v1{path}", self.token, body, **more)


class Source:
    """One of the company's own systems: it signs what it sends, and has no token."""

    def __init__(self, name: str, secret: str) -> None:
        self.name, self.secret = name, secret

    def send(self, path: str, body: Any, key: str = "", at: int | None = None, url: str = "") -> Answer:
        path, at = f"/api/v1{path}", at or int(time.time())
        content = f"{at}.{path}.".encode() + json.dumps(body).encode()
        signature = hmac.new(self.secret.encode(), content, hashlib.sha256).hexdigest()
        headers = {"X-Source": self.name, "X-Signed-At": str(at), "X-Signature": signature}
        headers["Idempotency-Key"] = key or secrets.token_hex(12)
        return call("POST", url + path, None, body, headers)

    def alert(self, service: str, name: str, key: str = "", **more: Any) -> Answer:
        body = {
            "service": service,
            "name": name,
            "severity": "WARNING",
            "status": "FIRING",
            "summary": f"{name} on {service}",
            "startedAt": stamp(),
        } | more
        return self.send("/alerts", body, key)


ESTATE = Source("estate", "local-estate-secret")


def stamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def open_incidents(person: Person, service: str = "") -> list[dict]:
    query = f"?service={service}" if service else ""
    return person.get(f"/incidents{query}")["incidents"]


def quiet_estate(person: Person) -> None:
    """Repairs everything in the sandbox, waits until its alerts are over, and closes what is open."""
    sandbox("/calm", {})
    # Only what the sandbox says of its own services. What a test has made up stays, and has a "-" in its name.
    firing = """SELECT count(*) FROM alert WHERE status = 'FIRING' AND source = 'estate' AND name NOT LIKE '%-%'
                AND service IN (SELECT name FROM service)"""
    wait_for(lambda: sql(firing) == "0", "the alerts are over", 120, 2, True)
    for change in person.get("/changes?waiting=true").body:
        said = Person("mona").post(f"/changes/{change['id']}/approvals", {"decision": "REJECT", "note": "Left behind"})
        check(said.status < 300, f"{change['number']} was rejected ({said.text[:150]})", quiet=True)
    under_way = "SELECT count(*) FROM change WHERE finished_at IS NULL"
    wait_for(lambda: sql(under_way) == "0", "no change is on its way", 60, 1, True)
    for incident in open_incidents(person):
        # The anomaly model looks at five minutes, so it needs longer to calm down. This silences it.
        body = {"outcome": "FALSE_ALARM", "note": "Closed before the next test"}
        closed = person.post(f"/incidents/{incident['id']}/closing", body)
        check(closed.status < 300, f"{incident['number']} was closed ({closed.text[:150]})", quiet=True)


def advised(person: Person, incident: str, seconds: float = 180, needs: str = "DONE") -> dict:
    """Waits until the newest investigation has ended, and returns the incident."""

    def ready() -> dict | None:
        found = detail(person, incident)
        runs = found["investigations"]
        return found if runs and runs[0]["status"] != "RUNNING" else None

    found = wait_for(ready, "the agents finished", seconds)
    run = found["investigations"][0]
    check(run["status"] == needs, f"with an advice ({run['status']} {run['reason'] or ''})", quiet=True)
    return found


def status_of(person: Person, incident: str) -> str:
    return detail(person, incident)["incident"]["status"]


def sandbox(path: str, body: Any = None) -> dict:
    """The switchboard of the sandbox: break a service, or let the sandbox itself misbehave."""
    answer = call("POST" if body is not None else "GET", f"http://localhost:8092/control{path}", None, body)
    check(answer.status < 300, f"the sandbox answered {answer.status} to {path}", quiet=True)
    return answer.body


def incident_of(person: Person, *services: str, seconds: float = 90) -> dict:
    """Waits for the incident that a fault leads to."""
    found = lambda: [i for i in open_incidents(person) if not services or i["service"] in services]  # noqa: E731
    return wait_for(found, f"an incident opened ({', '.join(services) or 'any service'})", seconds)[0]


def detail(person: Person, incident: str) -> dict:
    return person.get(f"/incidents/{incident}").body


def compose(*command: str, stdin: str | None = None) -> str:
    """Run something inside one of the containers of this project."""
    done = subprocess.run(["docker", "compose", *command], cwd=ROOT, input=stdin, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"docker compose {' '.join(command)} failed: {done.stderr[-500:]}")
    return done.stdout.strip()


def sql(query: str) -> str:
    client = ["postgres", "psql", "-U", "opspilot", "-d", "opspilot", "-Atc"]
    return compose("exec", "-T", *client, query)


def metric(expression: str) -> list[dict]:
    """What Prometheus answers to an expression."""
    query = urllib.parse.urlencode({"query": expression})
    answer = call("GET", f"http://localhost:9090/api/v1/query?{query}")
    return answer["data"]["result"] if answer.status == 200 else []


def check(condition: Any, message: str, quiet: bool = False) -> None:
    if not condition:
        print(f"FAILED: {message}", flush=True)
        sys.exit(1)
    if not quiet:
        print(f"ok: {message}", flush=True)


def wait_for(
    look: Callable[[], Any], message: str, seconds: float = 90, every: float = 1.0, quiet: bool = False
) -> Any:
    """Ask again until there is a result, and stop everything when there is none in time."""
    until = time.monotonic() + seconds
    while not (found := look()):
        if time.monotonic() > until:
            check(False, f"{message} (waited {seconds:.0f} s)")
        time.sleep(every)
    check(True, message, quiet)
    return found
