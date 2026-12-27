# Author: Animesh Kumar Dubey
"""The part of PostgreSQL that belongs to the agents: what they know, and where each investigation is."""

from __future__ import annotations

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

SCHEMA = """
SELECT pg_advisory_xact_lock(727002);
CREATE SCHEMA IF NOT EXISTS agents;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS agents.knowledge (
    id        text PRIMARY KEY,
    tenant    text NOT NULL,
    kind      text NOT NULL,
    title     text NOT NULL,
    body      text NOT NULL,
    outcome   text,
    embedding vector(384) NOT NULL
);
CREATE INDEX IF NOT EXISTS knowledge_by_tenant ON agents.knowledge (tenant, kind);
"""


def connect(url: str, size: int = 5, only_reads: bool = False) -> ConnectionPool:
    """Opens without waiting, so the service starts while the database is still coming up."""
    limits = "-c statement_timeout=10000 -c search_path=agents,public"
    return ConnectionPool(
        url,
        min_size=1,
        max_size=size,
        timeout=5,
        open=True,
        # The steps of an investigation are kept by LangGraph, which asks for these three.
        kwargs={"row_factory": dict_row, "autocommit": True, "prepare_threshold": 0,
                "options": limits + (" -c default_transaction_read_only=on" if only_reads else "")},
        check=ConnectionPool.check_connection,
    )  # fmt: skip


def prepare(pool: ConnectionPool) -> None:
    with pool.connection() as db:
        with db.transaction():
            db.execute(SCHEMA, prepare=False)  # several statements at once
        # Not in one transaction: LangGraph makes some of its indexes while others read.
        db.execute("SELECT pg_advisory_lock(727003)")
        try:
            PostgresSaver(db).setup()
        finally:
            db.execute("SELECT pg_advisory_unlock(727003)")
