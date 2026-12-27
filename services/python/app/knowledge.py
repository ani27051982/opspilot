# Author: Animesh Kumar Dubey
"""Runbooks, and past incidents that resemble this one.

The store is pgvector in PostgreSQL, or Pinecone when VECTOR_STORE says so. Either way a search is
limited to the company's own documents and the shared ones. The embedding is a hashed bag of words and
letter groups: it needs no model download, gives the same vector everywhere, and is good enough to
find one of a few hundred short texts (tests/test_knowledge.py measures it).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx
from psycopg_pool import ConnectionPool

from app.config import Settings

SIZE = 384
SHARED = "*"
MOST_SECTIONS = 20
_COMMON = frozenset(
    "a an and are as at be before by for from has in is it its no not of on one or that the this to "
    "was when with".split()
)


@dataclass(frozen=True)
class Document:
    id: str
    tenant: str
    kind: str  # runbook or incident
    title: str
    body: str
    outcome: str | None = None


@dataclass(frozen=True)
class Found:
    document: Document
    similarity: float


def embed(text: str) -> list[float]:
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _COMMON]
    parts = Counter(words)
    parts.update(f"{a} {b}" for a, b in zip(words, words[1:], strict=False))
    for word in set(words):
        padded = f"#{word}#"
        parts.update({padded[i : i + 4]: 0.4 for i in range(max(len(padded) - 3, 0))})
    vector = [0.0] * SIZE
    for part, count in parts.items():
        digest = hashlib.blake2b(part.encode(), digest_size=8).digest()
        sign = 1.0 if digest[0] % 2 else -1.0
        vector[int.from_bytes(digest[1:], "big") % SIZE] += sign * math.log1p(count)
    length = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / length for v in vector]


def _text(document: Document) -> str:
    return f"{document.title}. {document.title}. {document.body}"


class KnowledgeStore(Protocol):
    def add(self, documents: Iterable[Document]) -> None: ...
    def remove(self, ids: list[str]) -> None: ...
    def search(self, tenant: str, text: str, kinds: list[str], limit: int) -> list[Found]: ...


class PgKnowledge:
    def __init__(self, pool: ConnectionPool) -> None:
        self.pool = pool

    def add(self, documents: Iterable[Document]) -> None:
        with self.pool.connection() as db, db.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO agents.knowledge (id, tenant, kind, title, body, outcome, embedding) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s::vector) ON CONFLICT (id) DO UPDATE SET "
                "title = excluded.title, body = excluded.body, outcome = excluded.outcome, "
                "embedding = excluded.embedding",
                [(d.id, d.tenant, d.kind, d.title, d.body, d.outcome, str(embed(_text(d)))) for d in documents],
            )

    def remove(self, ids: list[str]) -> None:
        with self.pool.connection() as db:
            db.execute("DELETE FROM agents.knowledge WHERE id = ANY(%s)", [ids])

    def search(self, tenant: str, text: str, kinds: list[str], limit: int) -> list[Found]:
        with self.pool.connection() as db:
            rows = db.execute(
                "SELECT id, tenant, kind, title, body, outcome, 1 - (embedding <=> %(v)s::vector) AS similarity "
                "FROM agents.knowledge WHERE tenant = ANY(%(tenants)s) AND kind = ANY(%(kinds)s) "
                "ORDER BY embedding <=> %(v)s::vector LIMIT %(limit)s",
                {"v": str(embed(text)), "tenants": [tenant, SHARED], "kinds": kinds, "limit": limit},
            ).fetchall()
        return [Found(Document(**row), round(similarity, 3)) for row in rows
                for similarity in [row.pop("similarity")]]  # fmt: skip


class PineconeKnowledge:
    """The same calls against a Pinecone index with 384 dimensions and the cosine measure."""

    def __init__(self, index_url: str, api_key: str, client: httpx.Client | None = None) -> None:
        self.http = client or httpx.Client(timeout=3)
        self.url = index_url.rstrip("/")
        self.headers = {"Api-Key": api_key, "X-Pinecone-API-Version": "2025-04"}

    def _post(self, path: str, body: dict) -> dict:
        answer = self.http.post(f"{self.url}{path}", json=body, headers=self.headers)
        answer.raise_for_status()
        return answer.json()

    def add(self, documents: Iterable[Document]) -> None:
        vectors = [
            {
                "id": d.id,
                "values": embed(_text(d)),
                "metadata": {k: v for k, v in d.__dict__.items() if k != "id" and v is not None},
            }
            for d in documents
        ]
        self._post("/vectors/upsert", {"vectors": vectors})

    def remove(self, ids: list[str]) -> None:
        self._post("/vectors/delete", {"ids": ids})

    def search(self, tenant: str, text: str, kinds: list[str], limit: int) -> list[Found]:
        answer = self._post(
            "/query",
            {
                "vector": embed(text),
                "topK": limit,
                "includeMetadata": True,
                "filter": {"tenant": {"$in": [tenant, SHARED]}, "kind": {"$in": kinds}},
            },
        )
        return [Found(Document(id=m["id"], **m["metadata"]), round(m["score"], 3)) for m in answer["matches"]]


def open_store(settings: Settings, pool: ConnectionPool) -> KnowledgeStore:
    if settings.vector_store == "pinecone":
        return PineconeKnowledge(settings.pinecone_index, settings.pinecone_api_key)
    return PgKnowledge(pool)


def seeds() -> list[Document]:
    rows = json.loads((Path(__file__).parent / "seed" / "runbooks.json").read_text())
    return [document for row in rows for document in runbook(SHARED, row)]


def runbook(tenant: str, book: dict) -> list[Document]:
    """One document for each section, so that a citation points to the part that matters."""
    owner = "" if tenant == SHARED else f"{tenant}/"
    return [
        Document(
            id=f"{owner}{book['id']}#{number}",
            tenant=tenant,
            kind="runbook",
            title=f"{book['title']}: {section['title']}",
            body=section["text"],
        )
        for number, section in enumerate(book["sections"], 1)
    ]


def save_runbook(store: KnowledgeStore, tenant: str, book: dict) -> list[Document]:
    """A new version takes the place of the old one, also when it has fewer sections."""
    documents = runbook(tenant, book)
    store.add(documents)
    name = documents[0].id.rpartition("#")[0]
    store.remove([f"{name}#{number}" for number in range(len(documents) + 1, MOST_SECTIONS + 1)])
    return documents


def closed_incident(tenant: str, incident: dict) -> Document:
    """What later investigations may learn from an incident that is over."""
    change = f" Fixed by: {incident['fix']}." if incident.get("fix") else ""
    return Document(
        id=f"{tenant}/{incident['number']}",
        tenant=tenant,
        kind="incident",
        title=f"{incident['number']} on {incident['service']}: {incident['title']}",
        body=f"{incident.get('rootCause') or 'The cause was not found.'}{change} {incident.get('note') or ''}".strip(),
        outcome=incident["outcome"],
    )
