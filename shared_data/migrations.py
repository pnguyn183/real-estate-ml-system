"""Checksum-verified, explicitly invoked PostgreSQL migrations."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from shared_data.config import DatabaseSettings, database_settings
from shared_data.db import write_transaction


_MIGRATION_NAME = re.compile(r"(?P<version>[0-9]{4})_[a-z0-9_]+\.sql\Z")


class MigrationError(RuntimeError):
    """Raised when a migration is malformed or has changed after application."""


def migration_files(directory: Path | None = None) -> list[tuple[int, Path, str, str]]:
    root = directory or Path(__file__).parent / "migrations"
    result = []
    for path in sorted(root.glob("*.sql")):
        match = _MIGRATION_NAME.fullmatch(path.name)
        if match is None:
            raise MigrationError(f"Invalid migration filename: {path.name}")
        source = path.read_text(encoding="utf-8")
        result.append((
            int(match.group("version")),
            path,
            hashlib.sha256(source.encode("utf-8")).hexdigest(),
            source,
        ))
    versions = [item[0] for item in result]
    if len(versions) != len(set(versions)):
        raise MigrationError("Migration versions must be unique.")
    return result


def apply_migrations(
    settings: DatabaseSettings | None = None,
    directory: Path | None = None,
) -> list[int]:
    selected = settings or database_settings()
    applied_now: list[int] = []
    files = migration_files(directory)
    with write_transaction(selected) as connection:
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtext('homenest-shared-data-migrations'))"
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS shared_data_schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                checksum TEXT NOT NULL,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )"""
        )
        known_versions = {item[0] for item in files}
        applied_versions = {
            row[0] for row in connection.execute(
                "SELECT version FROM shared_data_schema_migrations"
            ).fetchall()
        }
        missing = applied_versions - known_versions
        if missing:
            raise MigrationError(
                f"Applied migration files are missing from disk: {sorted(missing)}."
            )
    for version, path, checksum, source in files:
        with write_transaction(selected) as connection:
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtext('homenest-shared-data-migrations'))"
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS shared_data_schema_migrations (
                    version INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    checksum TEXT NOT NULL,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )"""
            )
            previous = connection.execute(
                "SELECT checksum FROM shared_data_schema_migrations WHERE version = %s",
                (version,),
            ).fetchone()
            if previous is not None:
                if previous[0] != checksum:
                    raise MigrationError(
                        f"Applied migration {path.name} has changed; add a new migration."
                    )
                continue
            connection.execute(source, prepare=False)
            connection.execute(
                """INSERT INTO shared_data_environment(singleton, target, database_name)
                   VALUES (TRUE, %s, %s)
                   ON CONFLICT (singleton) DO NOTHING""",
                (selected.target, selected.database),
            )
            marker = connection.execute(
                """SELECT target, database_name FROM shared_data_environment
                   WHERE singleton = TRUE"""
            ).fetchone()
            if marker is None or marker[0] != selected.target or marker[1] != selected.database:
                raise MigrationError(
                    "The database environment marker does not match the selected target."
                )
            connection.execute(
                """INSERT INTO shared_data_schema_migrations(version, name, checksum)
                   VALUES (%s, %s, %s)""",
                (version, path.name, checksum),
            )
            applied_now.append(version)
    return applied_now
