"""Pure mapping from local memory structures to canonical MemoryItem values."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .memory import canonicalize_path
from .memory_models import (
    MemoryItem,
    durable_topic_memory_key,
    episodic_note_memory_key,
    file_summary_memory_key,
    stable_content_hash,
    task_summary_memory_key,
)


def build_file_summary_item(
    *,
    path: str | Path,
    summary: dict[str, Any] | str,
    workspace_fingerprint: str,
    workspace_root: str | Path | None = None,
) -> MemoryItem | None:
    canonical_path = canonicalize_path(path, workspace_root).strip()
    if isinstance(summary, dict):
        content = str(summary.get("summary", "")).strip()
        metadata = {
            "created_at": summary.get("created_at"),
            "freshness": summary.get("freshness"),
        }
    else:
        content = str(summary).strip()
        metadata = {"created_at": None, "freshness": None}

    if not canonical_path or not content:
        return None

    return MemoryItem.from_content(
        memory_key=file_summary_memory_key(canonical_path),
        workspace_fingerprint=workspace_fingerprint,
        memory_type="file_summary",
        content=content,
        source_path=canonical_path,
        metadata=metadata,
    )


def build_task_summary_item(
    *,
    task_summary: str,
    session_id: str | None,
    workspace_fingerprint: str,
) -> MemoryItem | None:
    content = str(task_summary).strip()
    if not content:
        return None

    return MemoryItem.from_content(
        memory_key=task_summary_memory_key(session_id),
        workspace_fingerprint=workspace_fingerprint,
        memory_type="task_summary",
        content=content,
        session_id=session_id,
    )


def build_episodic_note_item(
    *,
    note: dict[str, Any],
    session_id: str | None,
    workspace_fingerprint: str,
) -> MemoryItem | None:
    content = str(note.get("text", "")).strip()
    if not content:
        return None

    note_index = _require_note_index(note)
    return MemoryItem.from_content(
        memory_key=episodic_note_memory_key(session_id, note_index),
        workspace_fingerprint=workspace_fingerprint,
        memory_type="episodic_note",
        content=content,
        session_id=session_id,
        tags=_string_list(note.get("tags", [])),
        metadata={
            "created_at": note.get("created_at"),
            "source": str(note.get("source", "")).strip(),
            "kind": str(note.get("kind", "episodic")).strip() or "episodic",
            "note_index": note_index,
        },
    )


def build_durable_topic_item(
    *,
    topic: dict[str, Any],
    notes: list[dict[str, Any]],
    workspace_fingerprint: str,
    updated_at: str | None = None,
) -> MemoryItem | None:
    topic_slug = str(topic.get("topic", "")).strip()
    summary = str(topic.get("summary", "")).strip()
    note_texts = [str(note.get("text", "")).strip() for note in notes if str(note.get("text", "")).strip()]
    content = "\n".join(part for part in [summary, *note_texts] if part)
    if not content:
        return None

    note_updated_at = next((note.get("created_at") for note in notes if note.get("created_at")), None)
    return MemoryItem(
        memory_key=durable_topic_memory_key(topic_slug),
        workspace_fingerprint=workspace_fingerprint,
        memory_type="durable_topic",
        content=content,
        content_hash=stable_content_hash(content),
        tags=_string_list(topic.get("tags", [])),
        source_path=f".pico/memory/topics/{topic_slug}.md",
        topic=topic_slug,
        metadata={
            "title": str(topic.get("title", "")).strip(),
            "summary": summary,
            "updated_at": updated_at or note_updated_at,
            "note_count": len(note_texts),
        },
    )


def _require_note_index(note: dict[str, Any]) -> int:
    if "note_index" not in note:
        raise ValueError("episodic_note memory_key requires note_index")
    try:
        note_index = int(note["note_index"])
    except (TypeError, ValueError) as exc:
        raise ValueError("episodic_note memory_key requires integer note_index") from exc
    if note_index < 0:
        raise ValueError("episodic_note memory_key requires non-negative note_index")
    return note_index


def _string_list(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple, set)):
        items = value
    else:
        items = [value]
    result = []
    seen = set()
    for item in items:
        text = str(item).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return result
