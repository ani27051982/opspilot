# Author: Animesh Kumar Dubey
"""Which service calls which, in Neo4j. The catalog in the API leads; this copy answers questions about paths."""

from __future__ import annotations

from typing import Any

from neo4j import READ_ACCESS, GraphDatabase

DEEPEST = 6


class Dependencies:
    def __init__(self, url: str, user: str, password: str) -> None:
        self.driver = GraphDatabase.driver(
            url, auth=(user, password), connection_timeout=3, max_transaction_retry_time=5,
            connection_acquisition_timeout=5, notifications_min_severity="OFF",
        )  # fmt: skip

    def close(self) -> None:
        self.driver.close()

    def prepare(self) -> None:
        self.driver.execute_query(
            "CREATE CONSTRAINT one_service IF NOT EXISTS FOR (s:Service) REQUIRE (s.tenant, s.name) IS UNIQUE"
        )

    def put(self, tenant: str, service: dict[str, Any]) -> None:
        """The service and exactly the calls that it names now. An older message changes nothing."""
        self.driver.execute_query(
            "MERGE (s:Service {tenant: $tenant, name: $name}) WITH s WHERE coalesce(s.revision, 0) <= $revision "
            "SET s.team = $team, s.tier = $tier, s.language = $language, s.revision = $revision "
            "WITH s OPTIONAL MATCH (s)-[old:CALLS]->(o:Service) WHERE NOT o.name IN $calls DELETE old "
            "WITH DISTINCT s UNWIND $calls AS name MERGE (c:Service {tenant: $tenant, name: name}) "
            "MERGE (s)-[:CALLS]->(c)",
            tenant=tenant, name=service["name"], team=service["team"], tier=service["tier"],
            language=service["language"], revision=service["revision"], calls=service["dependsOn"],
        )  # fmt: skip

    def _ask(self, question: str, **values: Any) -> list[dict[str, Any]]:
        with self.driver.session(default_access_mode=READ_ACCESS) as session:
            return session.execute_read(lambda tx: tx.run(question, values).data())

    def about(self, tenant: str, service: str) -> dict[str, Any] | None:
        rows = self._ask(
            "MATCH (s:Service {tenant: $tenant, name: $name}) "
            "OPTIONAL MATCH (s)-[:CALLS]->(c) WITH s, collect(c.name) AS calls "
            "OPTIONAL MATCH (by)-[:CALLS]->(s) "
            "RETURN s.name AS name, s.team AS team, s.tier AS tier, s.language AS language, calls, "
            "collect(by.name) AS calledBy",
            tenant=tenant, name=service,
        )  # fmt: skip
        return rows[0] if rows else None

    def impact(self, tenant: str, service: str) -> list[dict[str, Any]]:
        """Everything that would notice, with the shortest way there."""
        return self._ask(
            "MATCH (s:Service {tenant: $tenant, name: $name}) "
            f"MATCH way = shortestPath((by:Service)-[:CALLS*1..{DEEPEST}]->(s)) WHERE by <> s "
            "RETURN by.name AS service, by.tier AS tier, length(way) AS distance, [n IN nodes(way) | n.name] AS path "
            "ORDER BY distance, tier, service",
            tenant=tenant, name=service,
        )  # fmt: skip

    def map(self, tenant: str) -> dict[str, Any]:
        services = self._ask(
            "MATCH (s:Service {tenant: $tenant}) RETURN s.name AS name, s.team AS team, s.tier AS tier ORDER BY name",
            tenant=tenant,
        )
        calls = self._ask(
            "MATCH (a:Service {tenant: $tenant})-[:CALLS]->(b) RETURN a.name AS from, b.name AS to ORDER BY from, to",
            tenant=tenant,
        )
        return {"services": services, "calls": calls}
