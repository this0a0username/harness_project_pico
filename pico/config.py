"""Configuration helpers for optional Pico infrastructure."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping
from urllib.parse import urlsplit, urlunsplit

SUPPORTED_MEMORY_BACKENDS = ("local", "postgres")


@dataclass(frozen=True, repr=False)
class DatabaseConfig:
    memory_backend: str
    database_url: str | None

    def __repr__(self) -> str:
        return (
            "DatabaseConfig("
            f"memory_backend={self.memory_backend!r}, "
            f"database_url={mask_database_url(self.database_url)!r})"
        )


def mask_database_url(database_url: str | None) -> str | None:
    if not database_url:
        return None
    parts = urlsplit(database_url)
    if not parts.password:
        return database_url
    username = parts.username or ""
    hostname = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    userinfo = f"{username}:***@" if username else "***@"
    return urlunsplit((parts.scheme, f"{userinfo}{hostname}{port}", parts.path, parts.query, parts.fragment))


def load_database_config(environ: Mapping[str, str] | None = None) -> DatabaseConfig:
    env = os.environ if environ is None else environ
    memory_backend = env.get("PICO_MEMORY_BACKEND", "local").strip().lower() or "local"
    database_url = env.get("PICO_DATABASE_URL")
    if database_url is not None:
        database_url = database_url.strip() or None

    if memory_backend not in SUPPORTED_MEMORY_BACKENDS:
        supported = ", ".join(SUPPORTED_MEMORY_BACKENDS)
        raise ValueError(
            f"invalid value for PICO_MEMORY_BACKEND: {memory_backend!r}; "
            f"supported values: {supported}"
        )
    if memory_backend == "postgres" and not database_url:
        raise ValueError("PICO_DATABASE_URL is required when PICO_MEMORY_BACKEND=postgres")

    return DatabaseConfig(memory_backend=memory_backend, database_url=database_url)
