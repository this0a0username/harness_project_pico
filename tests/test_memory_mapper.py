import pytest

from pico.memory_mapper import (
    build_durable_topic_item,
    build_episodic_note_item,
    build_file_summary_item,
    build_task_summary_item,
)
from pico.memory_models import stable_content_hash


def test_build_file_summary_item_maps_canonical_identity_and_metadata(tmp_path):
    workspace = tmp_path / "workspace"
    source = workspace / "pico" / "runtime.py"
    source.parent.mkdir(parents=True)
    source.write_text("demo\n", encoding="utf-8")
    summary = {
        "summary": "runtime summary",
        "created_at": "2026-04-07T10:00:00+00:00",
        "freshness": "file-sha",
    }

    item = build_file_summary_item(
        path=source,
        summary=summary,
        workspace_fingerprint="workspace-a",
        workspace_root=workspace,
    )

    assert item.memory_type == "file_summary"
    assert item.memory_key == "file:pico/runtime.py"
    assert item.workspace_fingerprint == "workspace-a"
    assert item.session_id is None
    assert item.content == "runtime summary"
    assert item.source_path == "pico/runtime.py"
    assert item.topic is None
    assert item.tags == []
    assert item.content_hash == stable_content_hash("runtime summary")
    assert item.metadata == {
        "created_at": "2026-04-07T10:00:00+00:00",
        "freshness": "file-sha",
    }


def test_build_file_summary_item_normalizes_windows_style_path(tmp_path):
    workspace = tmp_path / "workspace"
    source = workspace / "pico" / "runtime.py"
    source.parent.mkdir(parents=True)
    source.write_text("demo\n", encoding="utf-8")

    item = build_file_summary_item(
        path="pico\\runtime.py",
        summary={"summary": "runtime summary", "freshness": "file-sha"},
        workspace_fingerprint="workspace-a",
        workspace_root=workspace,
    )

    assert item.memory_key == "file:pico/runtime.py"
    assert "\\" not in item.memory_key


def test_build_file_summary_item_is_deterministic_and_keeps_freshness_out_of_hash():
    summary_a = {"summary": "same summary", "created_at": "t1", "freshness": "file-v1"}
    summary_b = {"summary": "same summary", "created_at": "t2", "freshness": "file-v2"}

    item_a = build_file_summary_item(
        path="pico/runtime.py",
        summary=summary_a,
        workspace_fingerprint="workspace-a",
    )
    item_b = build_file_summary_item(
        path="pico/runtime.py",
        summary=summary_b,
        workspace_fingerprint="workspace-a",
    )

    assert item_a.memory_key == item_b.memory_key
    assert item_a.content == item_b.content
    assert item_a.content_hash == item_b.content_hash
    assert item_a.metadata["freshness"] == "file-v1"
    assert item_b.metadata["freshness"] == "file-v2"


def test_build_file_summary_item_returns_none_for_empty_content():
    assert (
        build_file_summary_item(
            path="pico/runtime.py",
            summary={"summary": " "},
            workspace_fingerprint="workspace-a",
        )
        is None
    )


def test_build_task_summary_item_uses_session_identity_and_content_hash_version():
    first = build_task_summary_item(
        task_summary="First task",
        session_id="session-abc",
        workspace_fingerprint="workspace-a",
    )
    second = build_task_summary_item(
        task_summary="Second task",
        session_id="session-abc",
        workspace_fingerprint="workspace-a",
    )

    assert first.memory_type == "task_summary"
    assert first.memory_key == "session:session-abc:task_summary"
    assert first.session_id == "session-abc"
    assert first.content == "First task"
    assert first.memory_key == second.memory_key
    assert first.content_hash != second.content_hash


def test_build_task_summary_item_requires_session_for_non_empty_content():
    with pytest.raises(ValueError, match="session_id"):
        build_task_summary_item(
            task_summary="First task",
            session_id=None,
            workspace_fingerprint="workspace-a",
        )


def test_build_task_summary_item_returns_none_for_empty_content():
    assert (
        build_task_summary_item(
            task_summary=" ",
            session_id=None,
            workspace_fingerprint="workspace-a",
        )
        is None
    )


def test_build_episodic_note_item_uses_stored_note_index_not_content_identity():
    note = {
        "text": "pytest failed",
        "tags": ["test"],
        "source": "tool",
        "created_at": "2026-04-07T10:00:00+00:00",
        "note_index": 17,
        "kind": "episodic",
    }

    item = build_episodic_note_item(
        note=note,
        session_id="session-abc",
        workspace_fingerprint="workspace-a",
    )
    next_item = build_episodic_note_item(
        note={**note, "note_index": 18},
        session_id="session-abc",
        workspace_fingerprint="workspace-a",
    )

    assert item.memory_type == "episodic_note"
    assert item.memory_key == "session:session-abc:episodic:17"
    assert next_item.memory_key == "session:session-abc:episodic:18"
    assert item.content_hash == next_item.content_hash
    assert item.metadata == {
        "created_at": "2026-04-07T10:00:00+00:00",
        "source": "tool",
        "kind": "episodic",
        "note_index": 17,
    }


def test_build_episodic_note_item_requires_session_and_note_index():
    note = {"text": "pytest failed", "note_index": 1}
    with pytest.raises(ValueError, match="session_id"):
        build_episodic_note_item(
            note=note,
            session_id=None,
            workspace_fingerprint="workspace-a",
        )
    with pytest.raises(ValueError, match="note_index"):
        build_episodic_note_item(
            note={"text": "pytest failed"},
            session_id="session-abc",
            workspace_fingerprint="workspace-a",
        )


def test_build_episodic_note_item_returns_none_for_empty_content():
    assert (
        build_episodic_note_item(
            note={"text": " ", "note_index": 1},
            session_id="session-abc",
            workspace_fingerprint="workspace-a",
        )
        is None
    )


def test_build_durable_topic_item_maps_topic_level_identity_and_content():
    topic = {
        "topic": "project-conventions",
        "title": "Project Conventions",
        "summary": "Stable repository conventions.",
        "tags": ["convention"],
    }
    notes = [
        {"text": "Tests use pytest.", "created_at": "2026-04-07T10:00:00+00:00"},
        {"text": "Database support remains optional.", "created_at": "2026-04-07T10:00:00+00:00"},
    ]

    item = build_durable_topic_item(
        topic=topic,
        notes=notes,
        workspace_fingerprint="workspace-a",
        updated_at="2026-04-07T10:00:00+00:00",
    )

    assert item.memory_type == "durable_topic"
    assert item.memory_key == "topic:project-conventions"
    assert item.topic == "project-conventions"
    assert item.session_id is None
    assert item.tags == ["convention"]
    assert item.source_path == ".pico/memory/topics/project-conventions.md"
    assert item.content == (
        "Stable repository conventions.\n"
        "Tests use pytest.\n"
        "Database support remains optional."
    )
    assert item.content_hash == stable_content_hash(item.content)
    assert item.metadata == {
        "title": "Project Conventions",
        "summary": "Stable repository conventions.",
        "updated_at": "2026-04-07T10:00:00+00:00",
        "note_count": 2,
    }


def test_build_durable_topic_item_content_change_updates_hash_but_not_identity():
    topic = {"topic": "project-conventions", "summary": "Stable repository conventions."}

    first = build_durable_topic_item(
        topic=topic,
        notes=[{"text": "Tests use pytest."}],
        workspace_fingerprint="workspace-a",
    )
    second = build_durable_topic_item(
        topic=topic,
        notes=[{"text": "Tests use pytest."}, {"text": "Database support remains optional."}],
        workspace_fingerprint="workspace-a",
    )

    assert first.memory_key == second.memory_key
    assert first.content_hash != second.content_hash


def test_build_durable_topic_item_updated_at_does_not_affect_content_hash():
    topic = {"topic": "project-conventions", "summary": "Stable repository conventions."}
    notes = [{"text": "Tests use pytest."}]

    first = build_durable_topic_item(
        topic=topic,
        notes=notes,
        workspace_fingerprint="workspace-a",
        updated_at="t1",
    )
    second = build_durable_topic_item(
        topic=topic,
        notes=notes,
        workspace_fingerprint="workspace-a",
        updated_at="t2",
    )

    assert first.memory_key == second.memory_key
    assert first.content_hash == second.content_hash
    assert first.metadata["updated_at"] == "t1"
    assert second.metadata["updated_at"] == "t2"


def test_build_durable_topic_item_returns_none_for_empty_content():
    assert (
        build_durable_topic_item(
            topic={"topic": "project-conventions", "summary": " "},
            notes=[],
            workspace_fingerprint="workspace-a",
        )
        is None
    )
