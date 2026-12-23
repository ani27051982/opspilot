# Author: Animesh Kumar Dubey
"""Calls the read-only tools over MCP. The company comes from the case and never from a model."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server import MCPServer

from app import telemetry
from app.resilience import Guard, Unavailable

log = logging.getLogger("opspilot.tools")
SECONDS = 5.0


class Tools:
    """One retry, because reading twice does no harm, and then a breaker of its own."""

    def __init__(self, server: str | MCPServer, token: Callable[[], str] | None = None, open_for: float = 30.0) -> None:
        self.server, self.token = server, token
        self.guard = Guard("tools", failures=5, open_for=open_for, at_once=15)
        telemetry.gauge("opspilot_breaker_open", "tools", lambda: float(self.guard.open))

    def __call__(self, name: str, tenant: str, **arguments: Any) -> dict[str, Any]:
        given = {"tenant": tenant, **arguments}
        try:
            return self.guard.call(lambda: self._call(name, given))
        except Unavailable as error:
            telemetry.tool_calls.add(1, {"tool": name, "result": "failed"})
            log.info("The tool %s is asked again: %s", name, error)
        return self.guard.call(lambda: self._call(name, given))

    def _call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        try:
            result = asyncio.run(asyncio.wait_for(self._ask(name, arguments), SECONDS))
        except Exception as error:  # the library raises many kinds, some of them in groups
            first: BaseException = error
            while isinstance(first, BaseExceptionGroup):
                first = first.exceptions[0]
            raise ValueError(f"{type(first).__name__}: {first}") from error
        telemetry.tool_calls.add(1, {"tool": name, "result": "answered"})
        return result

    async def _ask(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if isinstance(self.server, str):
            headers = {"Authorization": f"Bearer {self.token()}"} if self.token else {}
            async with httpx2.AsyncClient(headers=headers, timeout=SECONDS) as http:
                async with Client(streamable_http_client(self.server, http_client=http)) as client:
                    return await self._result(client, name, arguments)
        async with Client(self.server) as client:
            return await self._result(client, name, arguments)

    @staticmethod
    async def _result(client: Client, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        result = await client.call_tool(name, arguments)
        if result.is_error:
            raise ValueError(f"{name}: {result.content[0].text[:200]}")
        return result.structured_content
