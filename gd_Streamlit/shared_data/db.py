"""PostgreSQL access that verifies the isolated target before each transaction."""

from __future__ import annotations

from contextlib import contextmanager
from collections.abc import Sequence
from typing import Any, Generator, Protocol

from shared_data.config import (
    DatabaseSettings,
    database_settings,
    validate_database_settings,
)


class DatabaseTargetError(RuntimeError):
    """Raised when the connected PostgreSQL database is unexpected."""


class DatabaseCursor(Protocol):
    def fetchone(self) -> Sequence[Any] | None: ...

    def fetchall(self) -> list[Sequence[Any]]: ...

    @property
    def rowcount(self) -> int: ...


class DatabaseConnection(Protocol):
    def execute(
        self, query: str, params: Any = None, *, prepare: bool | None = None,
        binary: bool = False,
    ) -> DatabaseCursor: ...

    def transaction(self) -> Any: ...

    def close(self) -> None: ...


def connect(settings: DatabaseSettings | None = None) -> DatabaseConnection:
    import psycopg

    selected = settings or database_settings()
    validate_database_settings(selected)
    return psycopg.connect(
        selected.dsn,
        connect_timeout=3,
        application_name=f"homenest-shared-data-{selected.target}",
    )


def verify_database_target(
    connection: DatabaseConnection, settings: DatabaseSettings
) -> None:
    validate_database_settings(settings)
    row = connection.execute(
        "SELECT current_database(), current_setting('server_version_num')"
    ).fetchone()
    if row is None or row[0] != settings.database:
        actual = row[0] if row else "unavailable"
        raise DatabaseTargetError(
            f"Refusing database operation: expected {settings.database}, connected to {actual}."
        )
    marker_table = connection.execute(
        "SELECT to_regclass('public.shared_data_environment')"
    ).fetchone()
    if marker_table and marker_table[0] is not None:
        marker = connection.execute(
            """SELECT target, database_name FROM shared_data_environment
               WHERE singleton = TRUE"""
        ).fetchone()
        if marker is None or marker[0] != settings.target or marker[1] != settings.database:
            raise DatabaseTargetError(
                f"Refusing database operation: the database is not marked for {settings.target}."
            )
    else:
        migration_table = connection.execute(
            "SELECT to_regclass('public.shared_data_schema_migrations')"
        ).fetchone()
        if migration_table and migration_table[0] is not None:
            applied = connection.execute(
                "SELECT EXISTS (SELECT 1 FROM shared_data_schema_migrations)"
            ).fetchone()
            if applied and applied[0]:
                raise DatabaseTargetError(
                    "Refusing database operation: an initialized database is missing its environment marker."
                )


@contextmanager
def write_transaction(
    settings: DatabaseSettings | None = None,
) -> Generator[DatabaseConnection, None, None]:
    selected = settings or database_settings()
    validate_database_settings(selected)
    connection = connect(selected)
    try:
        with connection.transaction():
            verify_database_target(connection, selected)
            yield connection
            verify_database_target(connection, selected)
    finally:
        connection.close()


@contextmanager
def read_transaction(
    settings: DatabaseSettings | None = None,
) -> Generator[DatabaseConnection, None, None]:
    selected = settings or database_settings()
    validate_database_settings(selected)
    connection = connect(selected)
    try:
        with connection.transaction():
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            verify_database_target(connection, selected)
            yield connection
            verify_database_target(connection, selected)
    finally:
        connection.close()
