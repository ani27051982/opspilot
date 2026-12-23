# Author: Animesh Kumar Dubey
"""Real servers for the tests: PostgreSQL with pgvector, Redis, ClickHouse, Neo4j and Kafka (Redpanda)."""

from __future__ import annotations

import json
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import jwt
import numpy as np
import psycopg
import pytest
import redis
from cryptography.hazmat.primitives.asymmetric import rsa
from testcontainers.core.container import DockerContainer

from app import database
from app.dependencies import Dependencies
from app.observations import Observations


def reachable(probe, seconds: float = 90.0) -> None:
    deadline = time.monotonic() + seconds
    while True:
        try:
            probe()
            return
        except Exception:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.2)


@pytest.fixture(scope="session")
def redis_url():
    with DockerContainer("redis:8-alpine").with_exposed_ports(6379) as box:
        url = f"redis://{box.get_container_host_ip()}:{box.get_exposed_port(6379)}"
        reachable(redis.Redis.from_url(url).ping)
        yield url


@pytest.fixture(scope="session")
def postgres_url():
    box = (
        DockerContainer("pgvector/pgvector:pg16")
        .with_env("POSTGRES_PASSWORD", "test-only")
        .with_command("postgres -c fsync=off")
        .with_exposed_ports(5432)
    )
    with box:
        url = f"postgresql://postgres:test-only@{box.get_container_host_ip()}:{box.get_exposed_port(5432)}/postgres"
        reachable(lambda: psycopg.connect(url, connect_timeout=2).close())
        yield url


@pytest.fixture
def database_url(postgres_url):
    """An empty database for each test."""
    name = f"test_{time.monotonic_ns()}"
    with psycopg.connect(postgres_url, autocommit=True) as db:
        db.execute(f"CREATE DATABASE {name}")
    return postgres_url.rsplit("/", 1)[0] + f"/{name}"


@pytest.fixture
def pool(database_url):
    with database.connect(database_url) as pool:
        database.prepare(pool)
        yield pool


@pytest.fixture(scope="session")
def clickhouse_url():
    box = (
        DockerContainer("clickhouse/clickhouse-server:25.8")
        .with_env("CLICKHOUSE_USER", "test")
        .with_env("CLICKHOUSE_PASSWORD", "test-only")
        .with_env("CLICKHOUSE_DB", "opspilot")
        .with_exposed_ports(8123)
    )
    with box:
        url = f"http://test:test-only@{box.get_container_host_ip()}:{box.get_exposed_port(8123)}/opspilot"
        reachable(lambda: Observations(url).prepare())
        yield url


@pytest.fixture
def store(clickhouse_url):
    return Observations(clickhouse_url)


@pytest.fixture(scope="session")
def neo4j_url():
    box = (
        DockerContainer("neo4j:5-community")
        .with_env("NEO4J_AUTH", "neo4j/test-only-1")
        .with_env("NEO4J_server_memory_heap_max__size", "512m")
        .with_exposed_ports(7687)
    )
    with box:
        url = f"bolt://{box.get_container_host_ip()}:{box.get_exposed_port(7687)}"
        reachable(lambda: Dependencies(url, "neo4j", "test-only-1").prepare())
        yield url


@pytest.fixture
def graph(neo4j_url):
    found = Dependencies(neo4j_url, "neo4j", "test-only-1")
    yield found
    found.close()


_companies = iter(range(1, 10_000))


@pytest.fixture
def tenant():
    """A company of its own for each test, so no test sees the data of another."""
    return f"company-{next(_companies)}"


class SignIn:
    """A small identity provider: keys to check tokens with, and tokens for services."""

    def __init__(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key())) | {"kid": "k1"}
        keys = json.dumps({"keys": [public]}).encode()
        outer = self
        self.asked = 0

        class Handler(BaseHTTPRequestHandler):
            def answer(self, body: bytes):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.answer(keys)

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                outer.asked += 1
                self.answer(json.dumps({"access_token": outer.token(), "expires_in": 60}).encode())

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def token(self, **changes) -> str:
        claims = {
            "iss": "https://issuer",
            "aud": "agent-service",
            "exp": time.time() + 60,
            "realm_access": {"roles": ["agent-caller", "tool-reader"]},
        }
        return jwt.encode(claims | changes, self.key, algorithm="RS256", headers={"kid": "k1"})


@pytest.fixture(scope="session")
def sign_in():
    return SignIn()


USUAL = {"request_rate": 100.0, "error_rate": 0.002, "latency_p95_ms": 80.0, "cpu": 0.4, "memory": 0.4,
         "pool_usage": 0.3, "queue_lag": 0.0, "restarts": 0.0, "replicas": 3.0}  # fmt: skip


def observe(store: Observations, tenant: str, service: str, trouble: dict | None = None, minutes: int = 6,
            before: int = 60) -> datetime:  # fmt: skip
    """An ordinary hour of signals, and then ``minutes`` of trouble. Returns the moment after it."""
    now, rng = datetime.now(UTC), np.random.default_rng(5)
    rows = []
    for second in range(0, before * 60, 10):
        at = now - timedelta(seconds=second)
        values = USUAL | (trouble or {} if second < minutes * 60 else {})
        for name, value in values.items():
            wobble = 1 if name in ("restarts", "replicas", "queue_lag") else rng.normal(1, 0.03)
            rows.append([tenant, service, name, at, value * wobble])
    store.add("metric", rows)
    return now + timedelta(seconds=1)


def event(kind: str, data: dict, number: int = 1, tenant: str = "northwind", at: str = "2026-12-09T12:00:00Z") -> dict:
    return {"eventId": f"{kind}-{number}", "type": kind, "at": at, "tenant": tenant, "data": data}
