"""PostgreSQL connection helpers for optional memory infrastructure."""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pico.config import DatabaseConfig


@dataclass(frozen=True)
class DatabaseInfo:
    database: str
    user: str


@dataclass(frozen=True)
class SchemaVersion:
    version: int
    name: str
    applied_at: datetime


def _load_psycopg():
    try:
        return importlib.import_module("psycopg")
    except ImportError as exc:
        raise RuntimeError(
            "PostgreSQL memory backend requires Pico's postgres optional dependencies. "
            "Install them with: uv sync --extra postgres"
        ) from exc


class PostgresConnection:
    def __init__(self, config: DatabaseConfig, *, connect_timeout: int = 5):
        self.config = config
        self.connect_timeout = connect_timeout
        self._connection: Any | None = None

    def __enter__(self) -> "PostgresConnection":
        self.connect()
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()

    @property
    def is_connected(self) -> bool:
        return self._connection is not None and not self._connection.closed

    def connect(self) -> None:
        if self.is_connected:
            return
        if self.config.memory_backend != "postgres":
            raise RuntimeError("PostgresConnection requires PICO_MEMORY_BACKEND=postgres")
        if not self.config.database_url:
            raise RuntimeError("PICO_DATABASE_URL is required for PostgreSQL connections")

        psycopg = _load_psycopg()
        try:
            self._connection = psycopg.connect(
                self.config.database_url,
                connect_timeout=self.connect_timeout,
                autocommit=True,
            )
        except Exception as exc:
            raise RuntimeError("Failed to connect to PostgreSQL") from exc

    def close(self) -> None:
        if self._connection is not None and not self._connection.closed:
            self._connection.close()
        self._connection = None

    def ping(self) -> bool:
        connection = self._require_connection()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                return cursor.fetchone()[0] == 1
        except Exception as exc:
            raise RuntimeError("PostgreSQL ping failed") from exc

    def transaction(self):
        return self._require_connection().transaction()

    def get_database_info(self) -> DatabaseInfo:
        connection = self._require_connection()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT current_database(), current_user")
                database, user = cursor.fetchone()
                return DatabaseInfo(database=database, user=user)
        except Exception as exc:
            raise RuntimeError("Failed to read PostgreSQL database identity") from exc

    def get_pgvector_version(self) -> str:
        connection = self._require_connection()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
                row = cursor.fetchone()
        except Exception as exc:
            raise RuntimeError("Failed to check pgvector extension") from exc
        if row is None:
            raise RuntimeError("pgvector extension is not enabled in the current database")
        return row[0]

    def get_schema_version(self) -> SchemaVersion:
        connection = self._require_connection()
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT version, name, applied_at
                    FROM schema_version
                    ORDER BY version DESC
                    LIMIT 1
                    """
                )
                row = cursor.fetchone()
        except Exception as exc:
            raise RuntimeError("Failed to read Pico schema_version table") from exc
        if row is None:
            raise RuntimeError("Pico schema_version table has no applied versions")
        version, name, applied_at = row
        return SchemaVersion(version=version, name=name, applied_at=applied_at)

    def _require_connection(self):
        if not self.is_connected:
            raise RuntimeError("PostgreSQL connection is not open")
        return self._connection
