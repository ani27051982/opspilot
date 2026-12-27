# Author: Animesh Kumar Dubey
"""What was observed and what is known, for the console. Only the OpsPilot API calls this service."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any

import httpx
from clickhouse_connect.driver.exceptions import Error as ClickHouseError
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from neo4j.exceptions import DriverError, Neo4jError
from psycopg import OperationalError
from psycopg_pool import PoolTimeout
from pydantic import BaseModel, Field

from app import anomaly, database, telemetry
from app.anomaly import AnomalyModel, Watch
from app.config import Settings
from app.dependencies import Dependencies
from app.knowledge import MOST_SECTIONS, open_store, save_runbook, seeds
from app.lakehouse import open_lakehouse, reliability
from app.observations import SIGNALS, Observations
from app.resilience import Guard, Unavailable
from app.security import ServiceAuth

log = logging.getLogger("opspilot.agents")
Tenant = Annotated[str, Query(min_length=1, max_length=60)]
Service = Annotated[str, Query(min_length=1, max_length=100)]
Minutes = Annotated[int, Query(ge=5, le=1440)]
POINTS = 120


class Section(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    text: str = Field(min_length=10, max_length=4000)


class Runbook(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    sections: list[Section] = Field(min_length=1, max_length=MOST_SECTIONS)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.read()
    pool = database.connect(settings.database_url)
    store = Observations(settings.clickhouse_url)
    graph = Dependencies(settings.neo4j_url, settings.neo4j_user, settings.neo4j_password)
    knowledge = open_store(settings, pool)
    watch = Watch(store, AnomalyModel.load())
    lakehouse = open_lakehouse(settings.env)
    history = Guard("lakehouse", failures=3, open_for=60, at_once=3)
    telemetry.gauge("opspilot_breaker_open", "lakehouse", lambda: float(history.open))

    @asynccontextmanager
    async def life(app: FastAPI) -> AsyncIterator[None]:
        database.prepare(pool)
        knowledge.add(seeds())
        yield
        graph.close()
        pool.close()
        telemetry.shut_down()

    app = FastAPI(title="OpsPilot agent service", version="1.0.0", lifespan=life)
    telemetry.configure("opspilot-agents", app)
    Checked = Depends(ServiceAuth(settings.jwks_url, settings.issuer, settings.audience, "agent-caller"))

    def problem(status: int, detail: str) -> JSONResponse:
        return JSONResponse({"status": status, "detail": detail}, status, media_type="application/problem+json")

    @app.exception_handler(RequestValidationError)
    def unusable(_: Request, error: RequestValidationError) -> JSONResponse:
        first = error.errors()[0]
        return problem(422, f"{'.'.join(map(str, first['loc'][1:]))}: {first['msg']}")

    @app.exception_handler(Unavailable)
    @app.exception_handler(ClickHouseError)
    @app.exception_handler(DriverError)
    @app.exception_handler(Neo4jError)
    @app.exception_handler(PoolTimeout)
    @app.exception_handler(OperationalError)
    @app.exception_handler(httpx.HTTPError)
    def away(_: Request, error: Exception) -> JSONResponse:
        log.warning("Something this service needs is away: %r", error)
        return problem(503, "Something this service needs does not answer")

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/v1/evidence", dependencies=[Checked])
    def evidence(tenant: Tenant, service: Service, minutes: Minutes = 60) -> dict[str, Any]:
        """Everything the evidence explorer shows about one service."""
        now = datetime.now(UTC)
        since, step = now - timedelta(minutes=minutes), max(minutes * 60 // POINTS, 5)
        series = store.series(tenant, service, SIGNALS, since, now, step)
        verdict = watch.look(tenant, service, now)
        return {
            "service": service,
            "from": since,
            "to": now,
            "signals": [
                {"name": name, "points": [{"at": at, "value": value} for at, value in points]}
                for name, points in series.items()
                if points
            ],
            "changes": store.changes(tenant, [service], since),
            "complaints": store.complaints(tenant, service, since, limit=10),
            "calls": store.calls(tenant, service, max(since, now - timedelta(hours=1))),
            "anomaly": verdict and {"model": watch.model.label, "score": verdict.score, "reasons": verdict.reasons},
        }

    @app.get("/v1/logs", dependencies=[Checked])
    def logs(
        tenant: Tenant, text: Annotated[str, Query(min_length=2, max_length=200)], service: str | None = None,
        minutes: Minutes = 60,
    ) -> dict[str, Any]:  # fmt: skip
        return {"lines": store.search(tenant, service, text, datetime.now(UTC) - timedelta(minutes=minutes), 100)}

    @app.get("/v1/map", dependencies=[Checked])
    def service_map(tenant: Tenant) -> dict[str, Any]:
        return graph.map(tenant)

    @app.get("/v1/impact", dependencies=[Checked])
    def impact(tenant: Tenant, service: Service) -> dict[str, Any]:
        return {"service": service, "impact": graph.impact(tenant, service)}

    @app.get("/v1/runbooks", dependencies=[Checked])
    def runbooks(tenant: Tenant, text: Annotated[str, Query(min_length=2, max_length=500)]) -> dict[str, Any]:
        found = knowledge.search(tenant, text, ["runbook"], 8)
        return {"sections": [{"id": f.document.id, "title": f.document.title, "text": f.document.body,
                              "similarity": f.similarity} for f in found]}  # fmt: skip

    @app.put("/v1/runbooks/{book}", dependencies=[Checked])
    def write_runbook(tenant: Tenant, book: str, body: Runbook) -> dict[str, Any]:
        documents = save_runbook(knowledge, tenant, {"id": book, **body.model_dump()})
        return {"sections": [document.id for document in documents]}

    @app.get("/v1/reports/reliability", dependencies=[Checked])
    def report(tenant: Tenant, first: Annotated[date, Query(alias="from")], to: date) -> dict[str, Any]:
        if to < first:
            raise HTTPException(422, "The last day is before the first")

        def read() -> dict[str, Any]:
            try:
                return reliability(lakehouse, tenant, first, to)
            except Exception as error:  # each engine raises its own kinds
                raise ValueError(str(error)) from error

        return history.call(read)

    @app.get("/v1/models", dependencies=[Checked])
    def models() -> dict[str, Any]:
        return {"anomaly": anomaly.report()}

    return app
