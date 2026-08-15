import os
from pathlib import Path

import pytest

from pico.config import DatabaseConfig
from pico.db.connection import PostgresConnection
from pico.db.memory_repository import MemoryRepository
from pico.memory_models import (
    MemoryItem,
    durable_topic_memory_key,
    episodic_note_memory_key,
    file_summary_memory_key,
    stable_content_hash,
    task_summary_memory_key,
)


class RollbackIntegrationTest(Exception):
    pass


def test_stable_content_hash_is_deterministic():
    assert stable_content_hash("same content") == stable_content_hash("same content")
    assert stable_content_hash("same content") != stable_content_hash("new content")


def test_memory_key_helpers_are_stable_and_workspace_relative(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = workspace / "pico" / "runtime.py"
    source.parent.mkdir()
    source.write_text("demo\n", encoding="utf-8")

    assert file_summary_memory_key(Path("pico") / "runtime.py", workspace) == "file:pico/runtime.py"
    assert file_summary_memory_key(source, workspace) == "file:pico/runtime.py"
    assert durable_topic_memory_key("project-conventions") == "topic:project-conventions"
    assert task_summary_memory_key("session-1") == "session:session-1:task_summary"
    assert episodic_note_memory_key("session-1", 7) == "session:session-1:episodic:7"


def test_memory_key_helpers_reject_missing_stable_identity():
    with pytest.raises(ValueError, match="session_id"):
        task_summary_memory_key(None)
    with pytest.raises(ValueError, match="session_id"):
        episodic_note_memory_key("", 1)
    with pytest.raises(ValueError, match="topic"):
        durable_topic_memory_key("")


def test_memory_item_from_content_computes_hash_and_defaults():
    item = MemoryItem.from_content(
        memory_key="file:pico/runtime.py",
        workspace_fingerprint="workspace-a",
        memory_type="file_summary",
        content="runtime summary",
        tags=["file"],
        metadata={"source": "test"},
    )

    assert item.content_hash == stable_content_hash("runtime summary")
    assert item.is_active is True
    assert item.tags == ["file"]
    assert item.metadata == {"source": "test"}


def test_real_memory_repository_roundtrip_when_test_database_url_is_set():
    database_url = os.environ.get("PICO_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("PICO_TEST_DATABASE_URL is not set")

    config = DatabaseConfig(memory_backend="postgres", database_url=database_url)
    with PostgresConnection(config) as db:
        repository = MemoryRepository(db)
        connection = db._require_connection()
        try:
            with connection.transaction():
                original = MemoryItem.from_content(
                    workspace_fingerprint="repo-test-workspace-a",
                    memory_type="file_summary",
                    memory_key="file:pico/runtime.py",
                    content="runtime summary v1",
                    session_id="session-a",
                    tags=["file", "runtime"],
                    source_path="pico/runtime.py",
                    metadata={"source": "integration"},
                )

                inserted = repository.upsert(original)
                fetched = repository.get_by_key(
                    original.workspace_fingerprint,
                    original.memory_type,
                    original.memory_key,
                )

                assert fetched == inserted
                assert fetched.content == original.content
                assert fetched.tags == ["file", "runtime"]
                assert fetched.metadata == {"source": "integration"}

                duplicate = repository.upsert(original)
                assert duplicate.id == inserted.id
                assert _count_memory_items(connection, original.workspace_fingerprint) == 1

                updated = MemoryItem.from_content(
                    workspace_fingerprint=original.workspace_fingerprint,
                    memory_type=original.memory_type,
                    memory_key=original.memory_key,
                    content="runtime summary v2",
                    session_id="session-a",
                    tags=["file", "runtime"],
                    source_path="pico/runtime.py",
                    metadata={"source": "integration", "version": 2},
                )
                updated_result = repository.upsert(updated)

                assert updated_result.id == inserted.id
                assert updated_result.created_at == inserted.created_at
                assert updated_result.content == "runtime summary v2"
                assert updated_result.content_hash == stable_content_hash("runtime summary v2")
                assert _count_memory_items(connection, original.workspace_fingerprint) == 1

                workspace_b = MemoryItem.from_content(
                    workspace_fingerprint="repo-test-workspace-b",
                    memory_type="file_summary",
                    memory_key=original.memory_key,
                    content="workspace b summary",
                )
                type_b = MemoryItem.from_content(
                    workspace_fingerprint=original.workspace_fingerprint,
                    memory_type="durable_topic",
                    memory_key=original.memory_key,
                    content="same key, different type",
                )
                workspace_b_result = repository.upsert(workspace_b)
                type_b_result = repository.upsert(type_b)

                assert workspace_b_result.id != updated_result.id
                assert type_b_result.id != updated_result.id

                active = repository.list_active(original.workspace_fingerprint, memory_type="file_summary")
                assert [item.memory_key for item in active] == [original.memory_key]

                assert repository.deactivate(
                    original.workspace_fingerprint,
                    original.memory_type,
                    original.memory_key,
                ) is True
                assert repository.deactivate(
                    original.workspace_fingerprint,
                    original.memory_type,
                    "missing",
                ) is False
                assert repository.list_active(original.workspace_fingerprint, memory_type="file_summary") == []
                assert repository.get_by_key(
                    original.workspace_fingerprint,
                    original.memory_type,
                    original.memory_key,
                ).is_active is False

                raise RollbackIntegrationTest()
        except RollbackIntegrationTest:
            pass

        assert _count_memory_items(connection, "repo-test-workspace-a") == 0
        assert _count_memory_items(connection, "repo-test-workspace-b") == 0


def _count_memory_items(connection, workspace_fingerprint):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM memory_items WHERE workspace_fingerprint = %s",
            (workspace_fingerprint,),
        )
        return cursor.fetchone()[0]
