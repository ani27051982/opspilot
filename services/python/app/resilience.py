# Author: Animesh Kumar Dubey
"""A circuit breaker and a concurrency limit around calls to other services.

A guard never retries and never waits for a free slot: the callers in this service all have a
planned fallback, which is better than a queue.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import TypeVar

import httpx
import pybreaker

T = TypeVar("T")
log = logging.getLogger("opspilot.resilience")


class Unavailable(Exception):
    """The other service failed, is resting behind an open breaker, or has too many calls."""


class Guard:
    def __init__(self, name: str, failures: int, open_for: float, at_once: int) -> None:
        self.name = name
        self.breaker = pybreaker.CircuitBreaker(
            fail_max=failures, reset_timeout=open_for, name=name, listeners=[_LogChanges()]
        )
        self.slots = threading.BoundedSemaphore(at_once)

    def call(self, fn: Callable[[], T]) -> T:
        if not self.slots.acquire(blocking=False):
            raise Unavailable(f"too many calls to {self.name} at once")
        try:
            return self.breaker.call(fn)
        except pybreaker.CircuitBreakerError as exc:
            raise Unavailable(f"{self.name} is resting after failures") from exc
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            raise Unavailable(f"{self.name} failed: {type(exc).__name__}: {exc}") from exc
        finally:
            self.slots.release()

    @property
    def open(self) -> bool:
        return self.breaker.current_state == pybreaker.STATE_OPEN


class _LogChanges(pybreaker.CircuitBreakerListener):
    def state_change(self, cb, old_state, new_state) -> None:
        log.warning("Circuit breaker %s: %s to %s", cb.name, old_state.name, new_state.name)
