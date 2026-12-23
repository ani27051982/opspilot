# Author: Animesh Kumar Dubey
"""The sandbox: a made-up estate that sends telemetry and alerts, and the only place where commands run.

With SANDBOX_TARGET=kubernetes the commands go to deployments in one namespace of the cluster instead,
and no made-up telemetry is sent.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import kubernetes
from app.actions import Action, EstateTarget, RefusedError, Target
from app.commands import Commands
from app.estate import Estate
from app.faults import FAULTS, Change, start
from app.monitoring import Monitoring, Platform
from app.signing import CommandKey
from app.telemetry_out import Emitter

log = logging.getLogger("sandbox")


class ActionIn(BaseModel):
    action: str
    service: str
    parameters: dict[str, Any] = {}

    def wanted(self) -> Action:
        return Action(self.action, self.service, self.parameters)


class CommandIn(ActionIn):
    commandId: str = Field(pattern="^[a-z0-9-]{8,64}$")
    changeId: str
    approvedBy: list[str] = Field(min_length=1)
    expiresAt: datetime


class FaultIn(BaseModel):
    kind: str
    service: str | None = None


class Misbehaviour(BaseModel):
    """What the failure tests ask for."""

    lose_answers: int = 0  # carries the command out and then says nothing useful
    fail_undos: int = 0
    delay_seconds: float = 0.0


class Driver:
    """Lets time pass in the estate, and starts a fault now and then."""

    def __init__(self, estate: Estate, emitter: Emitter, monitoring: Monitoring, tick: float, fault_every: float,
                 clock: Callable[[], float] = time.time) -> None:  # fmt: skip
        self.estate, self.emitter, self.monitoring = estate, emitter, monitoring
        self.tick, self.fault_every, self.clock = tick, fault_every, clock
        self.kinds = list(FAULTS)
        self.next_fault = clock() + fault_every
        self.stop = threading.Event()

    def remember(self, minutes: float, wait: float = 5.0) -> None:
        """Sends an ordinary past, so that whoever looks at the signals knows what is usual here."""
        now, step = self.clock(), 30.0
        moments = [now - minutes * 60 + i * step for i in range(int(minutes * 60 / step))]
        while moments and not self.stop.is_set():
            try:
                self.emitter.send(self.estate, moments[0])
                moments.pop(0)
            except httpx.HTTPError as error:
                log.info("The collector is not there yet: %r", error)
                self.stop.wait(wait)

    def break_something(self, kind: str, service: str | None = None) -> None:
        change = start(self.estate, kind, service)
        if change:
            self.monitoring.changed(change)
        log.info("Started the fault %s", kind)

    def round(self) -> None:
        self.estate.advance(self.tick)
        if self.fault_every and self.clock() >= self.next_fault:
            self.next_fault = self.clock() + self.fault_every
            if all(map(self.estate.healthy, self.estate.services)):
                self.kinds.append(self.kinds.pop(0))
                self.break_something(self.kinds[-1])
        self.monitoring.look()
        try:
            self.emitter.send(self.estate, self.clock())
        except httpx.HTTPError as error:
            log.warning("The collector did not take the telemetry: %r", error)

    def run(self, history: float = 0.0) -> None:
        self.remember(history)
        while not self.stop.wait(self.tick):
            try:
                self.round()
            except Exception:
                log.exception("A round of the estate failed")


def create_app(env: Mapping[str, str] | None = None) -> FastAPI:
    env = dict(os.environ) if env is None else env
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    key = CommandKey(env["COMMAND_PUBLIC_KEY"])
    http = httpx.Client(timeout=5)
    driver: Driver | None = None
    target: Target
    if env.get("SANDBOX_TARGET", "estate") == "kubernetes":
        target = kubernetes.in_cluster(env["SANDBOX_NAMESPACE"], Path(env.get("ACCOUNT", kubernetes.ACCOUNT)), env)
    else:
        estate = Estate()
        target = EstateTarget(estate)
        platform = Platform(env["PLATFORM_URL"], env.get("SOURCE_NAME", "estate"), env["SOURCE_SECRET"], http)
        emitter = Emitter(env["TELEMETRY_URL"], env.get("TENANT", "northwind"), http)
        driver = Driver(estate, emitter, Monitoring(estate, platform, time.time),
                        float(env.get("TICK_SECONDS", "5")), float(env.get("FAULT_EVERY_SECONDS", "0")))  # fmt: skip
    commands = Commands(Path(env.get("DATA", "/data")) / "commands.db", target)
    told = Misbehaviour()

    @asynccontextmanager
    async def life(_: FastAPI) -> AsyncIterator[None]:
        if driver:
            past = float(env.get("HISTORY_MINUTES", "0"))
            threading.Thread(target=driver.run, args=(past,), daemon=True).start()
        yield
        if driver:
            driver.stop.set()

    app = FastAPI(title="OpsPilot sandbox", version="1.0.0", lifespan=life)
    app.state.driver = driver

    async def signed(request: Request) -> None:
        headers, body = request.headers, await request.body()
        path = request.url.path
        if not key.signed(headers.get("X-Signed-At"), headers.get("X-Signature"), request.method, path, body):
            raise HTTPException(401, "This request is not signed by the platform")

    Signed = Depends(signed)

    @app.exception_handler(RefusedError)
    def refused(_: Request, why: RefusedError) -> JSONResponse:
        return JSONResponse({"status": 422, "detail": str(why)}, 422)

    @app.exception_handler(httpx.HTTPError)
    def away(_: Request, why: httpx.HTTPError) -> JSONResponse:
        log.warning("The cluster did not answer: %r", why)
        return JSONResponse({"status": 503, "detail": "The cluster does not answer"}, 503)

    def known(service: str) -> str:
        if service not in target.services():
            raise HTTPException(404, "There is no such service in the sandbox")
        return service

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/v1/services/{service}", dependencies=[Signed])
    def facts(service: str) -> dict:
        return target.facts(known(service)) | target.health(service)

    @app.post("/v1/simulations", dependencies=[Signed])
    def simulate(body: ActionIn) -> dict:
        time.sleep(told.delay_seconds)
        return target.simulate(body.wanted())

    @app.post("/v1/commands", dependencies=[Signed])
    def run(body: CommandIn) -> dict:
        result = commands.run(body.commandId, body.wanted(), body.expiresAt)
        if told.lose_answers > 0:
            told.lose_answers -= 1
            raise HTTPException(504, "told to lose this answer")
        return result

    @app.get("/v1/commands/{command}", dependencies=[Signed])
    def look(command: str) -> dict:
        found = commands.get(command)
        if found is None:
            raise HTTPException(404, "This command never came")
        return found

    @app.post("/v1/commands/{command}/undo", dependencies=[Signed])
    def undo(command: str) -> dict:
        if told.fail_undos > 0:
            told.fail_undos -= 1
            raise HTTPException(503, "told to fail this undo")
        return commands.undo(command)

    if env.get("CONTROL_ENABLED", "false") == "true":

        @app.post("/control/faults", status_code=201)
        def fault(body: FaultIn) -> dict:
            if driver is None or body.kind not in FAULTS:
                raise HTTPException(404, f"The faults are {', '.join(FAULTS)}")
            driver.break_something(body.kind, body.service)
            return {"started": body.kind}

        @app.post("/control/calm", status_code=204)
        def calm() -> None:
            for name, version, before in driver.estate.calm() if driver else ():
                driver.monitoring.changed(Change(name, "DEPLOY", "Put right by hand", "sam.okafor", version, before))

        @app.post("/control/misbehaviour")
        def misbehave(body: Misbehaviour) -> dict:
            for name, value in body.model_dump().items():
                setattr(told, name, value)
            return body.model_dump()

        @app.get("/control/estate")
        def state() -> dict:
            return {name: target.facts(name) | target.health(name) for name in target.services()}

    return app
