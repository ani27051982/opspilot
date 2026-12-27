# Author: Animesh Kumar Dubey
"""The tools of the agents, over the Model Context Protocol. Every one of them only reads.

This runs as a service of its own with accounts that cannot write: a read-only ClickHouse user, read
transactions in Neo4j and in PostgreSQL. There is no tool that changes anything, so a model that was
talked into it by a log line could still not do it.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import uvicorn
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp

from app import database, telemetry
from app.anomaly import AnomalyModel, Watch
from app.config import Settings
from app.dependencies import Dependencies
from app.knowledge import Found, KnowledgeStore, open_store
from app.observations import Observations
from app.security import ServiceAuth

READS = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
LONGEST_MINUTES = 24 * 60


def _found(items: list[Found]) -> list[dict[str, Any]]:
    return [
        {"id": f.document.id, "title": f.document.title, "text": f.document.body, "outcome": f.document.outcome,
         "similarity": f.similarity}
        for f in items
    ]  # fmt: skip


def _since(minutes: int) -> datetime:
    return datetime.now(UTC) - timedelta(minutes=min(max(minutes, 1), LONGEST_MINUTES))


def create_server(
    store: Observations, graph: Dependencies, knowledge: KnowledgeStore, watch: Watch
) -> MCPServer:  # fmt: skip
    server = MCPServer(
        "opspilot-tools",
        instructions="Reads what was observed about the services of one company. Nothing here changes anything.",
        log_level="WARNING",
    )

    def tool(function):
        return server.tool(annotations=READS)(function)

    @tool
    def service_profile(tenant: str, service: str) -> dict[str, Any]:
        """Who owns a service, how important it is (tier 1 is the most), what it calls and what calls it."""
        return {"profile": graph.about(tenant, service)}

    @tool
    def signal_summary(tenant: str, service: str) -> dict[str, Any]:
        """Each signal of a service now, next to its usual value of the two hours before."""
        return {"signals": store.summary(tenant, service, datetime.now(UTC))}

    @tool
    def anomaly_score(tenant: str, service: str) -> dict[str, Any]:
        """What the anomaly model says about the last five minutes. 1 is the border to unusual."""
        verdict = watch.look(tenant, service, datetime.now(UTC))
        return {"model": watch.model.label, "verdict": verdict and {"score": verdict.score, "reasons": verdict.reasons}}

    @tool
    def recent_changes(tenant: str, services: list[str], minutes: int = 120) -> dict[str, Any]:
        """Deployments and changed settings of these services, the newest first."""
        return {"changes": store.changes(tenant, services, _since(minutes))}

    @tool
    def log_complaints(tenant: str, service: str, minutes: int = 15) -> dict[str, Any]:
        """The most common warnings and errors in the log of a service. The text was written by the service."""
        return {"complaints": store.complaints(tenant, service, _since(minutes))}

    @tool
    def calls_of(tenant: str, service: str, minutes: int = 15) -> dict[str, Any]:
        """How the calls from a service to the ones it depends on went, from traces."""
        return {"calls": store.calls(tenant, service, _since(minutes))}

    @tool
    def impact_of(tenant: str, service: str) -> dict[str, Any]:
        """Which services notice when this one is in trouble, and over which path."""
        return {"impact": graph.impact(tenant, service)}

    @tool
    def search_runbooks(tenant: str, text: str) -> dict[str, Any]:
        """The sections of the runbooks that fit a description best."""
        return {"found": _found(knowledge.search(tenant, text, ["runbook"], 4))}

    @tool
    def similar_incidents(tenant: str, text: str) -> dict[str, Any]:
        """Past incidents of this company that resemble a description, with how they ended."""
        return {"found": _found(knowledge.search(tenant, text, ["incident"], 3))}

    return server


class SignedIn(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, auth: ServiceAuth) -> None:
        super().__init__(app)
        self.auth = auth

    async def dispatch(self, request: Request, following):
        if request.url.path == "/health":
            return JSONResponse({"status": "ok"})
        # It may have to fetch the keys, and nobody else should wait for that.
        status, detail = await run_in_threadpool(self.auth.verdict, request.headers.get("Authorization"))
        return await following(request) if status == 200 else JSONResponse({"detail": detail}, status)


def create_app(settings: Settings | None = None) -> ASGIApp:
    settings = settings or Settings.read()
    telemetry.configure("opspilot-tools")
    logging.getLogger("mcp").setLevel(logging.WARNING)
    store = Observations(settings.clickhouse_url)
    graph = Dependencies(settings.neo4j_url, settings.neo4j_user, settings.neo4j_password)
    knowledge = open_store(settings, database.connect(settings.database_url, only_reads=True))
    server = create_server(store, graph, knowledge, Watch(store, AnomalyModel.load()))
    app = server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        # Callers are other services with a token, not browsers, so the address in a request says nothing.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    app.add_middleware(SignedIn, auth=ServiceAuth(settings.jwks_url, settings.issuer, settings.audience, "tool-reader"))
    return app


def main() -> None:
    uvicorn.run(create_app(), host="0.0.0.0", port=8003, log_level="warning")


if __name__ == "__main__":
    main()
