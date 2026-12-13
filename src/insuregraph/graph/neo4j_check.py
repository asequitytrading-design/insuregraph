"""Read-only Neo4j connection check and database inventory (Milestone 5a).

Before anything is loaded we answer three questions without changing the database:
1. Can we connect and authenticate with the settings from ``.env``?
2. Which server is it (version, edition), and does the configured database exist and run?
3. What is already in that database (labels, relationship types, constraints)? The default
   ``neo4j`` database may still hold Lab 01 data, and a load must not collide with it.

Safety: every Cypher statement this module runs is listed in ``READ_QUERIES`` and contains no
write clause (tested). ``RoutingControl.READ`` is used too, but it only routes queries in a
cluster; it is NOT access control, so the guarantee comes from the queries themselves.
The password is passed to the driver and never printed or logged.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from insuregraph.config import Neo4jSettings

READ_QUERIES: dict[str, str] = {
    "components": (
        "CALL dbms.components() YIELD name, versions, edition RETURN name, versions, edition"
    ),
    "databases": (
        "SHOW DATABASES YIELD name, currentStatus, default RETURN name, currentStatus, default"
    ),
    "labels": "MATCH (n) UNWIND labels(n) AS label RETURN label, count(*) AS n ORDER BY label",
    "relationships": "MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n ORDER BY type",
    "nodes": "MATCH (n) RETURN count(n) AS n",
    "constraints": (
        "SHOW CONSTRAINTS YIELD name, type, labelsOrTypes, properties "
        "RETURN name, type, labelsOrTypes, properties ORDER BY name"
    ),
}


class Neo4jCheckError(RuntimeError):
    """The check could not complete; the message says what to fix (never contains secrets)."""


class DriverLike(Protocol):
    def verify_connectivity(self) -> None: ...
    def get_server_info(self) -> Any: ...
    def execute_query(self, query: str, *args: Any, **kwargs: Any) -> Any: ...
    def close(self) -> None: ...


@dataclass(frozen=True)
class DatabaseInventory:
    database: str
    server_address: str
    server_agent: str
    edition: str
    version: str
    database_status: str  # "online", or what SHOW DATABASES says; "unknown" if not permitted
    total_nodes: int
    labels: dict[str, int] = field(default_factory=dict)
    relationship_types: dict[str, int] = field(default_factory=dict)
    constraints: tuple[str, ...] = ()

    @property
    def is_empty(self) -> bool:
        return self.total_nodes == 0


def open_driver(settings: Neo4jSettings) -> DriverLike:
    """Create a driver from validated settings; ``ConfigError`` if settings are incomplete."""
    from neo4j import GraphDatabase, NotificationMinimumSeverity  # imported lazily (offline use)

    s = settings.require()
    assert s.uri and s.username and s.password
    # Only WARNING notifications and above: INFORMATION ones such as "constraint already exists"
    # on an idempotent re-run are expected, and would bury the useful output.
    driver = GraphDatabase.driver(
        s.uri,
        auth=(s.username, s.password.reveal()),
        notifications_min_severity=NotificationMinimumSeverity.WARNING,
    )
    # Fail fast (M14c): one connection attempt now, rather than the driver retrying the first
    # query for ~30 s with a warning per attempt when the database is stopped.
    try:
        driver.verify_connectivity()
    except Exception:
        driver.close()
        raise
    return driver


def _read(driver: DriverLike, name: str, database: str) -> list[dict[str, Any]]:
    from neo4j import RoutingControl

    records, _, _ = driver.execute_query(
        READ_QUERIES[name], database_=database, routing_=RoutingControl.READ
    )
    return [dict(r) for r in records]


def check_database(driver: DriverLike, database: str) -> DatabaseInventory:
    """Connect, identify the server and describe ``database``. Read-only."""
    from neo4j.exceptions import AuthError, ClientError, ServiceUnavailable

    try:
        driver.verify_connectivity()
        info = driver.get_server_info()
    except AuthError as exc:
        raise Neo4jCheckError(
            "Authentication failed: check NEO4J_USERNAME / NEO4J_PASSWORD in .env"
        ) from exc
    except ServiceUnavailable as exc:
        raise Neo4jCheckError(
            "Cannot reach Neo4j at NEO4J_URI: is the database started in Neo4j Desktop, "
            "and is the Bolt port right?"
        ) from exc

    component = next(iter(_read(driver, "components", "system")), {})
    try:
        dbs = {r["name"]: r for r in _read(driver, "databases", "system")}
        if database not in dbs:
            raise Neo4jCheckError(
                f"Database {database!r} does not exist on this server; existing: "
                f"{sorted(dbs)}. Set NEO4J_DATABASE in .env (this check never creates one)."
            )
        status = str(dbs[database]["currentStatus"])
    except ClientError:  # e.g. no privilege to list databases
        status = "unknown"

    try:
        labels = {r["label"]: r["n"] for r in _read(driver, "labels", database)}
        rels = {r["type"]: r["n"] for r in _read(driver, "relationships", database)}
        total = _read(driver, "nodes", database)[0]["n"]
        constraints = tuple(
            f"{r['name']} ({r['type']} on {','.join(r['labelsOrTypes'] or [])}"
            f".{','.join(r['properties'] or [])})"
            for r in _read(driver, "constraints", database)
        )
    except ClientError as exc:
        raise Neo4jCheckError(f"Could not read database {database!r}: {exc.code}") from exc

    versions = component.get("versions") or ["?"]
    return DatabaseInventory(
        database=database,
        server_address=str(getattr(info, "address", "?")),
        server_agent=str(getattr(info, "agent", "?")),
        edition=str(component.get("edition", "?")),
        version=str(versions[0]),
        database_status=status,
        total_nodes=int(total),
        labels=labels,
        relationship_types=rels,
        constraints=constraints,
    )
