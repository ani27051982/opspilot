# Author: Animesh Kumar Dubey
"""Settings from the environment. The defaults fit the local platform."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    env: Mapping[str, str]
    database_url: str
    redis_url: str
    clickhouse_url: str
    neo4j_url: str
    neo4j_user: str
    neo4j_password: str
    jwks_url: str
    issuer: str
    audience: str
    token_url: str
    client_id: str
    client_secret: str
    tools_url: str
    model_url: str
    tokens_per_hour: int
    platform_url: str
    source_name: str
    source_secret: str
    vector_store: str
    pinecone_index: str
    pinecone_api_key: str
    detector_seconds: float

    @classmethod
    def read(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = dict(os.environ) if env is None else env
        return cls(
            env=env,
            database_url=env.get("DATABASE_URL", "postgresql://opspilot:opspilot-local-only@localhost:5437/opspilot"),
            redis_url=env.get("REDIS_URL", "redis://localhost:6383"),
            clickhouse_url=env.get("CLICKHOUSE_URL", "http://opspilot:opspilot-local-only@localhost:8123/opspilot"),
            neo4j_url=env.get("NEO4J_URL", "bolt://localhost:7687"),
            neo4j_user=env.get("NEO4J_USER", "neo4j"),
            neo4j_password=env.get("NEO4J_PASSWORD", "opspilot-local-only"),
            jwks_url=env.get("OIDC_JWK_SET_URI", ""),
            issuer=env.get("OIDC_ISSUER_URI", ""),
            audience=env.get("OIDC_AUDIENCE", "") or "agent-service",
            token_url=env.get("OIDC_TOKEN_URI", ""),
            client_id=env.get("SERVICE_CLIENT_ID", ""),
            client_secret=env.get("SERVICE_CLIENT_SECRET", ""),
            tools_url=env.get("TOOLS_URL", "http://localhost:8003/mcp"),
            model_url=env.get("MODEL_URL", "http://localhost:1975/v1"),
            tokens_per_hour=int(env.get("TOKENS_PER_TENANT_HOUR", "200000")),
            platform_url=env.get("PLATFORM_URL", "http://localhost:3000"),
            source_name=env.get("SOURCE_NAME", "anomaly-model"),
            source_secret=env.get("SOURCE_SECRET", ""),
            vector_store=env.get("VECTOR_STORE", "") or "pgvector",
            pinecone_index=env.get("PINECONE_INDEX", ""),
            pinecone_api_key=env.get("PINECONE_API_KEY", ""),
            detector_seconds=float(env.get("DETECTOR_SECONDS", "15")),
        )
