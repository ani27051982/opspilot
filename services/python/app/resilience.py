# Author: Animesh Kumar Dubey
"""A circuit breaker and a concurrency limit around calls to other services.

The breaker of the library holds a lock while it calls, so the calls would go one after the other. A
guard lets them run side by side and only tells the breaker how each one ended.

A guard never retries and never waits for a free slot: the callers in this service all have a
planned fallback, which is better than a queue.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from contextlib import suppress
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
        self.trial = threading.Lock()

    def call(self, fn: Callable[[], T]) -> T:
        if not self.slots.acquire(blocking=False):
            raise Unavailable(f"too many calls to {self.name} at once")
        try:
            return self._watched(fn) if self._closed else self._tried(fn)
        except pybreaker.CircuitBreakerError as exc:
            raise Unavailable(f"{self.name} is resting after failures") from exc
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            raise Unavailable(f"{self.name} failed: {type(exc).__name__}: {exc}") from exc
        finally:
            self.slots.release()

    @property
    def _closed(self) -> bool:
        return self.breaker.current_state == pybreaker.STATE_CLOSED

    def _watched(self, fn: Callable[[], T]) -> T:
        try:
            answer = fn()
        except Exception as error:
            if self._closed:
                self.breaker.call(_fail, error)
            raise
        if self._closed:
            with suppress(pybreaker.CircuitBreakerError):  # others failed in this very moment
                self.breaker.call(bool)
        return answer

    def _tried(self, fn: Callable[[], T]) -> T:
        """After the rest one call tries, and the others do not wait for it."""
        if not self.trial.acquire(blocking=False):
            raise pybreaker.CircuitBreakerError("another call is trying")
        try:
            return self._watched(fn) if self._closed else self.breaker.call(fn)
        finally:
            self.trial.release()

    @property
    def open(self) -> bool:
        return self.breaker.current_state == pybreaker.STATE_OPEN


def _fail(error: Exception) -> None:
    raise error


class _LogChanges(pybreaker.CircuitBreakerListener):
    def state_change(self, cb, old_state, new_state) -> None:
        log.warning("Circuit breaker %s: %s to %s", cb.name, old_state.name, new_state.name)
