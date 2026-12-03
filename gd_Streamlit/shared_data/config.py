"""Strict, local-only connection settings for shared-data Development/Test."""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlsplit


class SharedDataConfigurationError(RuntimeError):
    """Raised when a shared-data endpoint is missing or outside its safe target."""


_DATABASES = {
    "development": ("homenest_dev", 55432),
    "test": ("homenest_test", 55433),
}
_GRAPH_PORTS = {"development": 7480, "test": 7481}
_LOCAL_HOSTS = frozenset({"127.0.0.1", "::1"})


@dataclass(frozen=True)
class DatabaseSettings:
    target: str
    dsn: str = field(repr=False)
    database: str
    port: int


@dataclass(frozen=True)
class GraphSettings:
    target: str
    url: str
    user: str = field(repr=False)
    password: str = field(repr=False)
    database: str = "neo4j"


def _target(value: str | None) -> str:
    if value not in _DATABASES:
        raise SharedDataConfigurationError(
            "HOMENEST_DATA_TARGET must be exactly 'development' or 'test'."
        )
    return value


def database_settings(environ=None) -> DatabaseSettings:
    import os

    env = os.environ if environ is None else environ
    target = _target(env.get("HOMENEST_DATA_TARGET"))
    dsn = env.get("HOMENEST_DATABASE_URL", "").strip()
    if not dsn:
        raise SharedDataConfigurationError("HOMENEST_DATABASE_URL is required.")
    try:
        parsed = urlsplit(dsn)
        hostname = (parsed.hostname or "").lower()
        port = parsed.port or 5432
        database = parsed.path.lstrip("/")
    except ValueError as error:
        raise SharedDataConfigurationError(
            "HOMENEST_DATABASE_URL is not a valid PostgreSQL URL."
        ) from error
    selected = DatabaseSettings(target, dsn, database, port)
    validate_database_settings(selected)
    return selected


def validate_database_settings(settings: DatabaseSettings) -> None:
    expected_database, expected_port = _DATABASES.get(settings.target, (None, None))
    try:
        parsed = urlsplit(settings.dsn)
        hostname = (parsed.hostname or "").lower()
        port = parsed.port or 5432
        database = parsed.path.lstrip("/")
    except ValueError as error:
        raise SharedDataConfigurationError(
            "HOMENEST_DATABASE_URL is not a valid PostgreSQL URL."
        ) from error
    if (expected_database is None
            or parsed.scheme not in {"postgres", "postgresql"}
            or hostname not in _LOCAL_HOSTS
            or port != expected_port
            or database != expected_database
            or settings.database != expected_database
            or settings.port != expected_port
            or parsed.query or parsed.fragment):
        raise SharedDataConfigurationError(
            f"The {settings.target} database must use loopback:{expected_port}/{expected_database}."
        )


def graph_settings(environ=None) -> GraphSettings:
    import os

    env = os.environ if environ is None else environ
    target = _target(env.get("HOMENEST_DATA_TARGET"))
    graph_target = env.get("HOMENEST_GRAPH_TARGET", "")
    if graph_target != target:
        raise SharedDataConfigurationError(
            "HOMENEST_GRAPH_TARGET must match HOMENEST_DATA_TARGET."
        )
    url = env.get("HOMENEST_GRAPH_URL", "").strip()
    user = env.get("HOMENEST_GRAPH_USER", "").strip()
    password = env.get("HOMENEST_GRAPH_PASSWORD", "")
    try:
        parsed = urlsplit(url)
        hostname = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError as error:
        raise SharedDataConfigurationError("HOMENEST_GRAPH_URL is invalid.") from error
    selected = GraphSettings(target, url.rstrip("/"), user, password)
    validate_graph_settings(selected)
    return selected


def validate_graph_settings(settings: GraphSettings) -> None:
    expected_port = _GRAPH_PORTS.get(settings.target)
    try:
        parsed = urlsplit(settings.url)
        hostname = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError as error:
        raise SharedDataConfigurationError("HOMENEST_GRAPH_URL is invalid.") from error
    if (expected_port is None
            or parsed.scheme not in {"http", "https"}
            or hostname not in _LOCAL_HOSTS
            or port != expected_port
            or settings.database != "neo4j"
            or parsed.path not in {"", "/"}
            or parsed.query or parsed.fragment
            or parsed.username is not None or parsed.password is not None):
        raise SharedDataConfigurationError(
            f"The {settings.target} graph must use a loopback URL on port {expected_port}."
        )
    if not settings.user or len(settings.password) < 12:
        raise SharedDataConfigurationError(
            "HOMENEST_GRAPH_USER and a 12-character HOMENEST_GRAPH_PASSWORD are required."
        )
