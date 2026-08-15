import os

import pytest

from pico.config import DatabaseConfig
from pico.db.connection import PostgresConnection
from pico.db.memory_repository import MemoryRepository
from pico.memory_indexer import MemoryIndexer
from pico.memory_models import MemoryItem


class RollbackIntegrationTest(Exception):
    pass


class FakeMemoryRepository:
    def __init__(self, active=()):
        self.active = list(active)
        self.upserted = []
        self.deactivated = []
        self.list_calls = []

    def list_active(self, workspace_fingerprint, memory_type=None, session_id=None):
        self.list_calls.append((workspace_fingerprint, memory_type, session_id))
        return [
            item
            for item in self.active
            if item.workspace_fingerprint == workspace_fingerprint
            and (memory_type is None or item.memory_type == memory_type)
            and (session_id is None or item.session_id == session_id)
            and item.is_active
        ]

    def upsert(self, item):
        self.upserted.append(item)
        existing = next(
            (
                active
                for active in self.active
                if active.workspace_fingerprint == item.workspace_fingerprint
                and active.memory_type == item.memory_type
                and active.memory_key == item.memory_key
            ),
            None,
        )
        if existing is None:
            self.active.append(item)
        return item

    def deactivate(self, workspace_fingerprint, memory_type, memory_key):
        self.deactivated.append((workspace_fingerprint, memory_type, memory_key))
        for index, item in enumerate(self.active):
            if (
                item.workspace_fingerprint == workspace_fingerprint
                and item.memory_type == memory_type
                and item.memory_key == memory_key
                and item.is_active
            ):
                self.active[index] = MemoryItem(
                    memory_key=item.memory_key,
                    workspace_fingerprint=item.workspace_fingerprint,
                    memory_type=item.memory_type,
                    content=item.content,
                    content_hash=item.content_hash,
                    session_id=item.session_id,
                    tags=item.tags,
                    source_path=item.source_path,
                    topic=item.topic,
                    metadata=item.metadata,
                    is_active=False,
                )
                return True
        return False


def memory_item(workspace, memory_type, memory_key, session_id=None, content="content"):
    return MemoryItem.from_content(
        workspace_fingerprint=workspace,
        memory_type=memory_type,
        memory_key=memory_key,
        session_id=session_id,
        content=content,
    )


def file_state(*paths):
    return {
        "file_summaries": {
            path: {"summary": f"{path} summary", "created_at": "t1", "freshness": f"{path}-hash"}
            for path in paths
        }
    }


def test_sync_file_summaries_upserts_when_db_is_empty():
    repository = FakeMemoryRepository()
    indexer = MemoryIndexer(repository, "workspace-a")

    result = indexer.sync_file_summaries(file_state("a.py", "b.py"))

    assert result.upserted_keys == ("file:a.py", "file:b.py")
    assert result.deactivated_keys == ()
    assert [item.memory_key for item in repository.upserted] == ["file:a.py", "file:b.py"]
    assert repository.list_calls == [("workspace-a", "file_summary", None)]


def test_repeated_sync_keeps_identity_and_does_not_deactivate():
    active = [
        memory_item("workspace-a", "file_summary", "file:a.py"),
        memory_item("workspace-a", "file_summary", "file:b.py"),
    ]
    repository = FakeMemoryRepository(active)
    indexer = MemoryIndexer(repository, "workspace-a")

    result = indexer.sync_file_summaries(file_state("a.py", "b.py"))

    assert result.upserted_keys == ("file:a.py", "file:b.py")
    assert result.deactivated_keys == ()


def test_sync_file_summaries_deactivates_removed_local_item():
    active = [
        memory_item("workspace-a", "file_summary", "file:a.py"),
        memory_item("workspace-a", "file_summary", "file:b.py"),
        memory_item("workspace-a", "file_summary", "file:c.py"),
    ]
    repository = FakeMemoryRepository(active)
    indexer = MemoryIndexer(repository, "workspace-a")

    result = indexer.sync_file_summaries(file_state("a.py", "b.py"))

    assert result.deactivated_keys == ("file:c.py",)
    assert repository.deactivated == [("workspace-a", "file_summary", "file:c.py")]


def test_sync_episodic_notes_handles_window_trimming():
    active = [
        memory_item("workspace-a", "episodic_note", f"session:session-a:episodic:{index}", "session-a")
        for index in range(8, 20)
    ]
    repository = FakeMemoryRepository(active)
    indexer = MemoryIndexer(repository, "workspace-a")
    state = {
        "episodic_notes": [
            {"text": f"note {index}", "note_index": index, "tags": [], "created_at": "t1"}
            for index in range(9, 21)
        ]
    }

    result = indexer.sync_episodic_notes(state, "session-a")

    assert "session:session-a:episodic:20" in result.upserted_keys
    assert result.deactivated_keys == ("session:session-a:episodic:8",)
    assert repository.list_calls == [("workspace-a", "episodic_note", "session-a")]


def test_sync_episodic_notes_is_session_isolated():
    active = [
        memory_item("workspace-a", "episodic_note", "session:session-a:episodic:1", "session-a"),
        memory_item("workspace-a", "episodic_note", "session:session-a:episodic:2", "session-a"),
        memory_item("workspace-a", "episodic_note", "session:session-b:episodic:1", "session-b"),
        memory_item("workspace-a", "episodic_note", "session:session-b:episodic:2", "session-b"),
    ]
    repository = FakeMemoryRepository(active)
    indexer = MemoryIndexer(repository, "workspace-a")
    state = {
        "episodic_notes": [
            {"text": "note 2", "note_index": 2},
            {"text": "note 3", "note_index": 3},
        ]
    }

    result = indexer.sync_episodic_notes(state, "session-a")

    assert result.upserted_keys == ("session:session-a:episodic:2", "session:session-a:episodic:3")
    assert result.deactivated_keys == ("session:session-a:episodic:1",)
    assert repository.deactivated == [("workspace-a", "episodic_note", "session:session-a:episodic:1")]


def test_sync_task_summary_is_session_isolated_and_empty_summary_deactivates_current_session():
    active = [
        memory_item("workspace-a", "task_summary", "session:session-a:task_summary", "session-a"),
        memory_item("workspace-a", "task_summary", "session:session-b:task_summary", "session-b"),
    ]
    repository = FakeMemoryRepository(active)
    indexer = MemoryIndexer(repository, "workspace-a")

    result = indexer.sync_task_summary({"working": {"task_summary": ""}}, "session-a")

    assert result.upserted_keys == ()
    assert result.deactivated_keys == ("session:session-a:task_summary",)
    assert repository.deactivated == [("workspace-a", "task_summary", "session:session-a:task_summary")]
    assert repository.list_calls == [("workspace-a", "task_summary", "session-a")]


def test_sync_workspace_isolation_for_file_summaries():
    active = [
        memory_item("workspace-a", "file_summary", "file:pico/runtime.py"),
        memory_item("workspace-b", "file_summary", "file:pico/runtime.py"),
    ]
    repository = FakeMemoryRepository(active)
    indexer = MemoryIndexer(repository, "workspace-a")

    result = indexer.sync_file_summaries({"file_summaries": {}})

    assert result.deactivated_keys == ("file:pico/runtime.py",)
    assert repository.deactivated == [("workspace-a", "file_summary", "file:pico/runtime.py")]


def test_sync_durable_topics_reconciles_workspace_topics(tmp_path):
    memory_root = tmp_path / ".pico" / "memory"
    topics_dir = memory_root / "topics"
    topics_dir.mkdir(parents=True)
    (memory_root / "MEMORY.md").write_text(
        "# Durable Memory Index\n\n"
        "- [topic-a](topics/topic-a.md): Topic A\n"
        "  - summary: Summary A\n"
        "  - tags: a\n"
        "- [topic-c](topics/topic-c.md): Topic C\n"
        "  - summary: Summary C\n"
        "  - tags: c\n",
        encoding="utf-8",
    )
    (topics_dir / "topic-a.md").write_text(
        "# Topic A\n\n- topic: topic-a\n- updated_at: t1\n\n## Notes\n- Note A\n",
        encoding="utf-8",
    )
    (topics_dir / "topic-c.md").write_text(
        "# Topic C\n\n- topic: topic-c\n- updated_at: t1\n\n## Notes\n- Note C\n",
        encoding="utf-8",
    )
    active = [
        memory_item("workspace-a", "durable_topic", "topic:topic-a"),
        memory_item("workspace-a", "durable_topic", "topic:topic-b"),
    ]
    repository = FakeMemoryRepository(active)
    indexer = MemoryIndexer(repository, "workspace-a", workspace_root=tmp_path)

    result = indexer.sync_durable_topics()

    assert result.upserted_keys == ("topic:topic-a", "topic:topic-c")
    assert result.deactivated_keys == ("topic:topic-b",)


def test_collectors_do_not_modify_local_state(tmp_path):
    state = {
        "working": {"task_summary": "Task"},
        "file_summaries": {"a.py": {"summary": "A"}},
        "episodic_notes": [{"text": "note", "note_index": 1}],
    }
    snapshot = {
        "working": dict(state["working"]),
        "file_summaries": {"a.py": dict(state["file_summaries"]["a.py"])},
        "episodic_notes": [dict(state["episodic_notes"][0])],
    }
    indexer = MemoryIndexer(FakeMemoryRepository(), "workspace-a", workspace_root=tmp_path)

    indexer.collect_file_summary_items(state)
    indexer.collect_task_summary_items(state, "session-a")
    indexer.collect_episodic_note_items(state, "session-a")

    assert state == snapshot


def test_real_memory_indexer_sync_when_test_database_url_is_set(tmp_path):
    database_url = os.environ.get("PICO_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("PICO_TEST_DATABASE_URL is not set")

    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    config = DatabaseConfig(memory_backend="postgres", database_url=database_url)
    with PostgresConnection(config) as db:
        repository = MemoryRepository(db)
        indexer = MemoryIndexer(repository, "indexer-workspace-a", workspace_root=workspace_root)
        other_indexer = MemoryIndexer(repository, "indexer-workspace-b", workspace_root=workspace_root)
        connection = db._require_connection()
        try:
            with connection.transaction():
                file_state_a = file_state("a.py", "b.py")
                result = indexer.sync_file_summaries(file_state_a)
                assert result.upserted_keys == ("file:a.py", "file:b.py")
                assert _active_count(connection, "indexer-workspace-a", "file_summary") == 2

                repeat = indexer.sync_file_summaries(file_state_a)
                assert repeat.deactivated_keys == ()
                assert _active_count(connection, "indexer-workspace-a", "file_summary") == 2

                removed = indexer.sync_file_summaries(file_state("a.py"))
                assert removed.deactivated_keys == ("file:b.py",)
                assert _is_active(connection, "indexer-workspace-a", "file_summary", "file:b.py") is False

                repository.upsert(
                    memory_item("indexer-workspace-b", "file_summary", "file:a.py", content="workspace b")
                )
                indexer.sync_file_summaries(file_state("a.py"))
                assert _is_active(connection, "indexer-workspace-b", "file_summary", "file:a.py") is True

                repository.upsert(
                    memory_item(
                        "indexer-workspace-a",
                        "episodic_note",
                        "session:session-a:episodic:8",
                        "session-a",
                    )
                )
                repository.upsert(
                    memory_item(
                        "indexer-workspace-a",
                        "episodic_note",
                        "session:session-b:episodic:1",
                        "session-b",
                    )
                )
                episodic_state = {
                    "episodic_notes": [
                        {"text": "note 9", "note_index": 9},
                        {"text": "note 10", "note_index": 10},
                    ]
                }
                episodic = indexer.sync_episodic_notes(episodic_state, "session-a")
                assert episodic.deactivated_keys == ("session:session-a:episodic:8",)
                assert _is_active(
                    connection,
                    "indexer-workspace-a",
                    "episodic_note",
                    "session:session-a:episodic:8",
                ) is False
                assert _is_active(
                    connection,
                    "indexer-workspace-a",
                    "episodic_note",
                    "session:session-b:episodic:1",
                ) is True

                other_indexer.sync_file_summaries(file_state("a.py"))
                assert _active_count(connection, "indexer-workspace-b", "file_summary") == 1

                raise RollbackIntegrationTest()
        except RollbackIntegrationTest:
            pass

        assert _active_count(connection, "indexer-workspace-a", "file_summary") == 0
        assert _active_count(connection, "indexer-workspace-b", "file_summary") == 0


def _active_count(connection, workspace_fingerprint, memory_type):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT COUNT(*)
            FROM memory_items
            WHERE workspace_fingerprint = %s
              AND memory_type = %s
              AND is_active = TRUE
            """,
            (workspace_fingerprint, memory_type),
        )
        return cursor.fetchone()[0]


def _is_active(connection, workspace_fingerprint, memory_type, memory_key):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT is_active
            FROM memory_items
            WHERE workspace_fingerprint = %s
              AND memory_type = %s
              AND memory_key = %s
            """,
            (workspace_fingerprint, memory_type, memory_key),
        )
        row = cursor.fetchone()
        return None if row is None else row[0]
