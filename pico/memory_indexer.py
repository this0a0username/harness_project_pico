"""Explicit synchronization from local memory state to memory_items."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .memory import DurableMemoryStore
from .memory_mapper import (
    build_durable_topic_item,
    build_episodic_note_item,
    build_file_summary_item,
    build_task_summary_item,
)
from .memory_models import MemoryItem


@dataclass(frozen=True)
class SyncResult:
    upserted_keys: tuple[str, ...] = ()
    deactivated_keys: tuple[str, ...] = ()


class MemoryIndexer:
    def __init__(self, repository, workspace_fingerprint: str, workspace_root: str | Path | None = None):
        self.repository = repository
        self.workspace_fingerprint = workspace_fingerprint
        self.workspace_root = Path(workspace_root) if workspace_root is not None else None

    def collect_file_summary_items(self, state: dict[str, Any]) -> list[MemoryItem]:
        items = []
        for path, summary in dict(state.get("file_summaries", {}) or {}).items():
            item = build_file_summary_item(
                path=path,
                summary=summary,
                workspace_fingerprint=self.workspace_fingerprint,
                workspace_root=self.workspace_root,
            )
            if item is not None:
                items.append(item)
        return items

    def collect_task_summary_items(self, state: dict[str, Any], session_id: str) -> list[MemoryItem]:
        working = state.get("working", {}) or {}
        item = build_task_summary_item(
            task_summary=str(working.get("task_summary", "")),
            session_id=session_id,
            workspace_fingerprint=self.workspace_fingerprint,
        )
        return [] if item is None else [item]

    def collect_episodic_note_items(self, state: dict[str, Any], session_id: str) -> list[MemoryItem]:
        items = []
        for note in list(state.get("episodic_notes", []) or []):
            item = build_episodic_note_item(
                note=dict(note),
                session_id=session_id,
                workspace_fingerprint=self.workspace_fingerprint,
            )
            if item is not None:
                items.append(item)
        return items

    def collect_durable_topic_items(self) -> list[MemoryItem]:
        if self.workspace_root is None:
            return []
        store = DurableMemoryStore(self.workspace_root / ".pico" / "memory")
        items = []
        for topic in store.load_index():
            notes = store.load_topic_notes(topic["topic"])
            item = build_durable_topic_item(
                topic=topic,
                notes=notes,
                workspace_fingerprint=self.workspace_fingerprint,
            )
            if item is not None:
                items.append(item)
        return items

    def sync_file_summaries(self, state: dict[str, Any]) -> SyncResult:
        return self._reconcile(self.collect_file_summary_items(state), memory_type="file_summary")

    def sync_task_summary(self, state: dict[str, Any], session_id: str) -> SyncResult:
        return self._reconcile(
            self.collect_task_summary_items(state, session_id),
            memory_type="task_summary",
            session_id=session_id,
        )

    def sync_episodic_notes(self, state: dict[str, Any], session_id: str) -> SyncResult:
        return self._reconcile(
            self.collect_episodic_note_items(state, session_id),
            memory_type="episodic_note",
            session_id=session_id,
        )

    def sync_durable_topics(self) -> SyncResult:
        return self._reconcile(self.collect_durable_topic_items(), memory_type="durable_topic")

    def _reconcile(
        self,
        current_items: list[MemoryItem],
        *,
        memory_type: str,
        session_id: str | None = None,
    ) -> SyncResult:
        active_items = self.repository.list_active(
            self.workspace_fingerprint,
            memory_type=memory_type,
            session_id=session_id,
        )
        current_keys = {item.memory_key for item in current_items}
        active_keys = {item.memory_key for item in active_items}

        upserted_keys = []
        for item in current_items:
            self.repository.upsert(item)
            upserted_keys.append(item.memory_key)

        deactivated_keys = []
        for memory_key in sorted(active_keys - current_keys):
            if self.repository.deactivate(self.workspace_fingerprint, memory_type, memory_key):
                deactivated_keys.append(memory_key)

        return SyncResult(tuple(upserted_keys), tuple(deactivated_keys))
