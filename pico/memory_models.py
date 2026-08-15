"""Shared memory item model for optional memory indexes."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .memory import canonicalize_path


def stable_content_hash(content: str) -> str:
    return hashlib.sha256(str(content).encode("utf-8")).hexdigest()


def file_summary_memory_key(path: str | Path, workspace_root: str | Path | None = None) -> str:
    return f"file:{canonicalize_path(path, workspace_root)}"


def durable_topic_memory_key(topic: str) -> str:
    topic = str(topic).strip()
    if not topic:
        raise ValueError("durable topic memory_key requires a topic")
    return f"topic:{topic}"


def task_summary_memory_key(session_id: str | None) -> str:
    session_id = str(session_id or "").strip()
    if not session_id:
        raise ValueError("task_summary memory_key requires session_id")
    return f"session:{session_id}:task_summary"


def episodic_note_memory_key(session_id: str | None, note_index: int) -> str:
    session_id = str(session_id or "").strip()
    if not session_id:
        raise ValueError("episodic_note memory_key requires session_id")
    return f"session:{session_id}:episodic:{int(note_index)}"


@dataclass(frozen=True)
class MemoryItem:
    memory_key: str
    workspace_fingerprint: str
    memory_type: str
    content: str
    content_hash: str
    session_id: str | None = None
    tags: list[str] = field(default_factory=list)
    source_path: str | None = None
    topic: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    is_active: bool = True
    id: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @classmethod
    def from_content(
        cls,
        *,
        memory_key: str,
        workspace_fingerprint: str,
        memory_type: str,
        content: str,
        session_id: str | None = None,
        tags: list[str] | None = None,
        source_path: str | None = None,
        topic: str | None = None,
        metadata: dict[str, Any] | None = None,
        is_active: bool = True,
    ) -> "MemoryItem":
        return cls(
            memory_key=memory_key,
            workspace_fingerprint=workspace_fingerprint,
            memory_type=memory_type,
            content=content,
            content_hash=stable_content_hash(content),
            session_id=session_id,
            tags=list(tags or []),
            source_path=source_path,
            topic=topic,
            metadata=dict(metadata or {}),
            is_active=is_active,
        )
