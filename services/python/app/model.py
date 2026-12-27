# Author: Animesh Kumar Dubey
"""The language model behind the agents, reached through the AI gateway.

The gateway knows the providers and holds their keys; the agents only know two names. When the first
model fails, the second one answers. Each has a circuit breaker, all calls of a process share a few
places, and a company has a budget of tokens for each hour. An answer has to fit the asked form
exactly; one that does not is asked for once more and then counts as no answer.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from typing import Any, Protocol, TypeVar

import httpx
import redis
from pydantic import BaseModel, ValidationError

from app import telemetry
from app.resilience import Guard, Unavailable

log = logging.getLogger("opspilot.model")
Answer = TypeVar("Answer", bound=BaseModel)
ROUTES = ("agent-primary", "agent-backup")
LONGEST_CALL = 45.0


class Model(Protocol):
    def ask(self, tenant: str, system: str, question: dict[str, Any], form: type[Answer], left: float) -> Answer: ...


class Budget:
    """Tokens of each company and hour, counted in Redis for all workers together.

    While Redis is away calls go on uncounted: this limits costs, it does not keep anything safe, and
    the calls of one investigation have a limit of their own.
    """

    def __init__(self, store: Any, per_hour: int, clock: Callable[[], float] = time.time) -> None:
        self.store, self.per_hour, self.clock = store, per_hour, clock

    @classmethod
    def connect(cls, url: str, per_hour: int) -> Budget:
        return cls(redis.Redis.from_url(url, socket_timeout=1, socket_connect_timeout=1), per_hour)

    def _key(self, tenant: str) -> str:
        return f"tokens:{tenant}:{int(self.clock() // 3600)}"

    def check(self, tenant: str) -> None:
        try:
            used = int(self.store.get(self._key(tenant)) or 0)
        except redis.RedisError as error:
            log.warning("The token budget was not checked: %s", type(error).__name__)
            return
        if used >= self.per_hour:
            raise Unavailable("the model budget of this hour is used up")

    def spend(self, tenant: str, tokens: int) -> None:
        try:
            with self.store.pipeline() as pipeline:
                pipeline.incrby(self._key(tenant), tokens)
                pipeline.expire(self._key(tenant), 7200)
                pipeline.execute()
        except redis.RedisError as error:
            log.warning("%d tokens were not counted: %s", tokens, type(error).__name__)


def instructions(system: str, form: type[BaseModel]) -> str:
    schema = json.dumps(form.model_json_schema())
    return f"{system}\n\nAnswer with one JSON object that fits this JSON Schema and nothing else:\n{schema}"


class GatewayModel:
    def __init__(self, url: str, budget: Budget, http: httpx.Client | None = None, at_once: int = 6,
                 open_for: float = 60.0) -> None:  # fmt: skip
        self.url, self.budget = url.rstrip("/") + "/chat/completions", budget
        self.http = http or httpx.Client()
        self.guards = {name: Guard(name, failures=3, open_for=open_for, at_once=at_once) for name in ROUTES}
        for name, guard in self.guards.items():
            telemetry.gauge("opspilot_breaker_open", name, lambda g=guard: float(g.open))

    def ask(self, tenant: str, system: str, question: dict[str, Any], form: type[Answer], left: float) -> Answer:
        """``left`` is how many seconds the investigation still has."""
        self.budget.check(tenant)
        until, failure = time.monotonic() + left, Unavailable("there is no time left")
        for route, guard in self.guards.items():
            for _ in range(2):
                seconds = until - time.monotonic()
                if seconds < 1:
                    raise failure
                try:
                    text = guard.call(lambda r=route, s=seconds: self._post(r, tenant, system, question, form, s))
                except Unavailable as error:
                    failure = error
                    telemetry.model_calls.add(1, {"route": route, "result": "failed"})
                    break  # the other model may be well
                try:
                    # PostgreSQL, which keeps the steps, takes no zero characters.
                    answer = form.model_validate_json(text.replace("\\u0000", ""))
                except ValidationError as error:
                    failure = Unavailable(f"{route} did not answer in the asked form")
                    log.warning("%s: %s", failure, error.errors()[0]["msg"])
                    telemetry.model_calls.add(1, {"route": route, "result": "unusable"})
                    continue
                telemetry.model_calls.add(1, {"route": route, "result": "answered"})
                return answer
        raise failure

    def _post(self, route: str, tenant: str, system: str, question: dict, form: type[BaseModel], left: float) -> str:
        body = {
            "model": route,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": instructions(system, form)},
                {"role": "user", "content": json.dumps(question, default=str)},
            ],
        }
        most = min(left, LONGEST_CALL)
        answer = self.http.post(self.url, json=body, timeout=(3, most, most, 3))
        found = answer.raise_for_status().json()
        self.budget.spend(tenant, int((found.get("usage") or {}).get("total_tokens") or 0))
        return found["choices"][0]["message"]["content"] or ""
