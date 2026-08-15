"""PostgreSQL repository for derived Pico memory items."""

from __future__ import annotations

import importlib
from typing import Any

from pico.db.connection import PostgresConnection
from pico.memory_models import MemoryItem


def _load_jsonb():
    try:
        return importlib.import_module("psycopg.types.json").Jsonb
    except ImportError as exc:
        raise RuntimeError(
            "PostgreSQL memory repository requires Pico's postgres optional dependencies. "
            "Install them with: uv sync --extra postgres"
        ) from exc


class MemoryRepository:
    def __init__(self, db: PostgresConnection):
        self.db = db

    def upsert(self, item: MemoryItem) -> MemoryItem:
        Jsonb = _load_jsonb()
        connection = self.db._require_connection()
        with self.db.transaction():
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO memory_items (
                        workspace_fingerprint,
                        session_id,
                        memory_type,
                        memory_key,
                        content,
                        tags,
                        source_path,
                        topic,
                        content_hash,
                        metadata,
                        is_active
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (workspace_fingerprint, memory_type, memory_key)
                    DO UPDATE SET
                        session_id = EXCLUDED.session_id,
                        content = EXCLUDED.content,
                        tags = EXCLUDED.tags,
                        source_path = EXCLUDED.source_path,
                        topic = EXCLUDED.topic,
                        content_hash = EXCLUDED.content_hash,
                        metadata = EXCLUDED.metadata,
                        is_active = EXCLUDED.is_active,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE memory_items.content_hash IS DISTINCT FROM EXCLUDED.content_hash
                       OR memory_items.session_id IS DISTINCT FROM EXCLUDED.session_id
                       OR memory_items.content IS DISTINCT FROM EXCLUDED.content
                       OR memory_items.tags IS DISTINCT FROM EXCLUDED.tags
                       OR memory_items.source_path IS DISTINCT FROM EXCLUDED.source_path
                       OR memory_items.topic IS DISTINCT FROM EXCLUDED.topic
                       OR memory_items.metadata IS DISTINCT FROM EXCLUDED.metadata
                       OR memory_items.is_active IS DISTINCT FROM EXCLUDED.is_active
                    RETURNING
                        id,
                        workspace_fingerprint,
                        session_id,
                        memory_type,
                        memory_key,
                        content,
                        tags,
                        source_path,
                        topic,
                        content_hash,
                        metadata,
                        is_active,
                        created_at,
                        updated_at
                    """,
                    self._item_params(item, Jsonb),
                )
                row = cursor.fetchone()
                if row is None:
                    return self.get_by_key(item.workspace_fingerprint, item.memory_type, item.memory_key)
                return self._row_to_item(row)

    def get_by_key(
        self,
        workspace_fingerprint: str,
        memory_type: str,
        memory_key: str,
    ) -> MemoryItem | None:
        connection = self.db._require_connection()
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    id,
                    workspace_fingerprint,
                    session_id,
                    memory_type,
                    memory_key,
                    content,
                    tags,
                    source_path,
                    topic,
                    content_hash,
                    metadata,
                    is_active,
                    created_at,
                    updated_at
                FROM memory_items
                WHERE workspace_fingerprint = %s
                  AND memory_type = %s
                  AND memory_key = %s
                """,
                (workspace_fingerprint, memory_type, memory_key),
            )
            row = cursor.fetchone()
        if row is None:
            return None
        return self._row_to_item(row)

    def list_active(
        self,
        workspace_fingerprint: str,
        memory_type: str | None = None,
        session_id: str | None = None,
    ) -> list[MemoryItem]:
        connection = self.db._require_connection()
        params: list[Any] = [workspace_fingerprint]
        filters = ["workspace_fingerprint = %s", "is_active = TRUE"]
        if memory_type is not None:
            filters.append("memory_type = %s")
            params.append(memory_type)
        if session_id is not None:
            filters.append("session_id = %s")
            params.append(session_id)
        query = f"""
            SELECT
                id,
                workspace_fingerprint,
                session_id,
                memory_type,
                memory_key,
                content,
                tags,
                source_path,
                topic,
                content_hash,
                metadata,
                is_active,
                created_at,
                updated_at
            FROM memory_items
            WHERE {' AND '.join(filters)}
            ORDER BY updated_at DESC, id DESC
        """
        with connection.cursor() as cursor:
            cursor.execute(query, tuple(params))
            rows = cursor.fetchall()
        return [self._row_to_item(row) for row in rows]

    def deactivate(
        self,
        workspace_fingerprint: str,
        memory_type: str,
        memory_key: str,
    ) -> bool:
        connection = self.db._require_connection()
        with self.db.transaction():
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE memory_items
                    SET is_active = FALSE,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE workspace_fingerprint = %s
                      AND memory_type = %s
                      AND memory_key = %s
                      AND is_active = TRUE
                    """,
                    (workspace_fingerprint, memory_type, memory_key),
                )
                return cursor.rowcount > 0

    @staticmethod
    def _item_params(item: MemoryItem, Jsonb):
        return (
            item.workspace_fingerprint,
            item.session_id,
            item.memory_type,
            item.memory_key,
            item.content,
            Jsonb(item.tags),
            item.source_path,
            item.topic,
            item.content_hash,
            Jsonb(item.metadata),
            item.is_active,
        )

    @staticmethod
    def _row_to_item(row) -> MemoryItem:
        return MemoryItem(
            id=row[0],
            workspace_fingerprint=row[1],
            session_id=row[2],
            memory_type=row[3],
            memory_key=row[4],
            content=row[5],
            tags=list(row[6] or []),
            source_path=row[7],
            topic=row[8],
            content_hash=row[9],
            metadata=dict(row[10] or {}),
            is_active=row[11],
            created_at=row[12],
            updated_at=row[13],
        )
