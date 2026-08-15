import json
import os

import pytest

from pico import FakeModelClient, MiniAgent, SessionStore, WorkspaceContext
from pico.config import DatabaseConfig


POSTGRES_TEST_CONFIG = DatabaseConfig(
    memory_backend="postgres",
    database_url="postgresql://test-user:test-pass@localhost:5432/test-db",
)


class FakeMemoryIndexer:
    def __init__(self, *, fail_on=()):
        self.fail_on = set(fail_on)
        self.calls = []
        self.snapshots = []

    def _record(self, name, state=None, session_id=None):
        if name in self.fail_on:
            raise RuntimeError(f"{name} failed")
        self.calls.append((name, session_id))
        if state is not None:
            self.snapshots.append((name, session_id, json.loads(json.dumps(state))))
        return f"{name}-result"

    def sync_task_summary(self, state, session_id):
        return self._record("task_summary", state, session_id)

    def sync_episodic_notes(self, state, session_id):
        return self._record("episodic_note", state, session_id)

    def sync_file_summaries(self, state):
        return self._record("file_summary", state, None)

    def sync_durable_topics(self):
        return self._record("durable_topic", None, None)


def build_workspace(tmp_path):
    (tmp_path / "README.md").write_text("demo\n", encoding="utf-8")
    return WorkspaceContext.build(tmp_path, repo_root_override=tmp_path)


def build_agent(tmp_path, outputs, *, indexer=None, config=POSTGRES_TEST_CONFIG, **kwargs):
    return MiniAgent(
        model_client=FakeModelClient(outputs),
        workspace=build_workspace(tmp_path),
        session_store=SessionStore(tmp_path / ".pico" / "sessions"),
        approval_policy=kwargs.pop("approval_policy", "auto"),
        database_config=config,
        memory_indexer=indexer,
        **kwargs,
    )


def test_local_memory_backend_does_not_initialize_postgres_pipeline(tmp_path):
    agent = build_agent(
        tmp_path,
        ["<final>Done.</final>"],
        config=DatabaseConfig(memory_backend="local", database_url=None),
    )

    assert agent.memory_indexer is None
    assert agent._memory_index_connection is None
    assert agent.ask("Remember the current task") == "Done."
    assert agent.memory_index_sync_failures == []


def test_postgres_startup_runs_full_reconciliation(tmp_path):
    indexer = FakeMemoryIndexer()

    agent = build_agent(tmp_path, [], indexer=indexer)

    assert agent.session["id"]
    assert indexer.calls == [
        ("task_summary", agent.session["id"]),
        ("episodic_note", agent.session["id"]),
        ("file_summary", None),
        ("durable_topic", None),
    ]


def test_resume_full_reconciliation_uses_existing_session_id(tmp_path):
    first_indexer = FakeMemoryIndexer()
    first = build_agent(tmp_path, [], indexer=first_indexer)
    first.memory.set_task_summary("Existing task")
    first.memory.append_note("Existing note", tags=("resume",))
    first.session["memory"] = first.memory.to_dict()
    first.session_store.save(first.session)

    resumed_indexer = FakeMemoryIndexer()
    resumed = MiniAgent.from_session(
        model_client=FakeModelClient([]),
        workspace=build_workspace(tmp_path),
        session_store=first.session_store,
        session_id=first.session["id"],
        approval_policy="auto",
        database_config=POSTGRES_TEST_CONFIG,
        memory_indexer=resumed_indexer,
    )

    assert resumed.session["id"] == first.session["id"]
    assert ("task_summary", first.session["id"]) in resumed_indexer.calls
    assert ("episodic_note", first.session["id"]) in resumed_indexer.calls
    task_snapshot = next(snapshot for snapshot in resumed_indexer.snapshots if snapshot[0] == "task_summary")
    assert task_snapshot[2]["working"]["task_summary"] == "Existing task"


def test_task_summary_mutation_syncs_after_user_message_is_persisted(tmp_path):
    indexer = FakeMemoryIndexer()
    agent = build_agent(tmp_path, ["<final>Done.</final>"], indexer=indexer)
    indexer.calls.clear()
    indexer.snapshots.clear()

    assert agent.ask("New task summary") == "Done."

    assert indexer.calls[0] == ("task_summary", agent.session["id"])
    persisted = json.loads(agent.session_path.read_text(encoding="utf-8"))
    assert persisted["memory"]["working"]["task_summary"] == "New task summary"
    assert indexer.snapshots[0][2]["working"]["task_summary"] == "New task summary"


def test_read_file_mutation_syncs_file_summary_and_episodic_notes(tmp_path):
    (tmp_path / "facts.txt").write_text("alpha\nbeta\n", encoding="utf-8")
    indexer = FakeMemoryIndexer()
    agent = build_agent(
        tmp_path,
        [
            '<tool>{"name":"read_file","args":{"path":"facts.txt","start":1,"end":2}}</tool>',
            "<final>Done.</final>",
        ],
        indexer=indexer,
    )
    indexer.calls.clear()
    indexer.snapshots.clear()

    assert agent.ask("Read facts.txt") == "Done."

    assert ("file_summary", None) in indexer.calls
    assert ("episodic_note", agent.session["id"]) in indexer.calls
    episodic_snapshot = [snapshot for snapshot in indexer.snapshots if snapshot[0] == "episodic_note"][-1]
    assert len(episodic_snapshot[2]["episodic_notes"]) == 1
    assert "alpha" in episodic_snapshot[2]["episodic_notes"][0]["text"]


def test_episodic_sync_reconciles_current_window_after_limit_trim(tmp_path):
    (tmp_path / "facts.txt").write_text("new fact\n", encoding="utf-8")
    indexer = FakeMemoryIndexer()
    agent = build_agent(
        tmp_path,
        [
            '<tool>{"name":"read_file","args":{"path":"facts.txt","start":1,"end":1}}</tool>',
            "<final>Done.</final>",
        ],
        indexer=indexer,
    )
    for index in range(12):
        agent.memory.append_note(f"old note {index}", tags=("old",))
    agent.session["memory"] = agent.memory.to_dict()
    agent.session_store.save(agent.session)
    indexer.calls.clear()
    indexer.snapshots.clear()

    assert agent.ask("Read facts.txt") == "Done."

    episodic_snapshot = [snapshot for snapshot in indexer.snapshots if snapshot[0] == "episodic_note"][-1]
    notes = episodic_snapshot[2]["episodic_notes"]
    assert len(notes) == 12
    assert all(note["text"] != "old note 0" for note in notes)
    assert any("new fact" in note["text"] for note in notes)


def test_write_file_invalidation_syncs_file_summaries(tmp_path):
    (tmp_path / "notes.txt").write_text("old\n", encoding="utf-8")
    indexer = FakeMemoryIndexer()
    agent = build_agent(
        tmp_path,
        [
            '<tool>{"name":"write_file","args":{"path":"notes.txt","content":"new\\n"}}</tool>',
            "<final>Done.</final>",
        ],
        indexer=indexer,
    )
    agent.memory.set_file_summary("notes.txt", "old summary")
    agent.session["memory"] = agent.memory.to_dict()
    agent.session_store.save(agent.session)
    indexer.calls.clear()
    indexer.snapshots.clear()

    assert agent.ask("Rewrite notes.txt") == "Done."

    assert ("file_summary", None) in indexer.calls
    file_snapshot = [snapshot for snapshot in indexer.snapshots if snapshot[0] == "file_summary"][-1]
    assert file_snapshot[2]["file_summaries"] == {}


def test_durable_promotion_syncs_after_markdown_write(tmp_path):
    indexer = FakeMemoryIndexer()
    agent = build_agent(
        tmp_path,
        ["<final>Project convention: Use constrained tools instead of guessing.</final>"],
        indexer=indexer,
    )
    indexer.calls.clear()

    assert "Project convention:" in agent.ask("Capture this stable fact into durable memory.")

    topic_path = tmp_path / ".pico" / "memory" / "topics" / "project-conventions.md"
    assert "Use constrained tools instead of guessing." in topic_path.read_text(encoding="utf-8")
    assert ("durable_topic", None) in indexer.calls


def test_runtime_incremental_sync_failure_does_not_rollback_local_memory(tmp_path):
    (tmp_path / "facts.txt").write_text("alpha\n", encoding="utf-8")
    indexer = FakeMemoryIndexer()
    agent = build_agent(
        tmp_path,
        [
            '<tool>{"name":"read_file","args":{"path":"facts.txt","start":1,"end":1}}</tool>',
            "<final>Done.</final>",
        ],
        indexer=indexer,
    )
    indexer.calls.clear()
    indexer.snapshots.clear()
    indexer.fail_on.add("episodic_note")

    assert agent.ask("Read facts.txt") == "Done."

    assert any("alpha" in note["text"] for note in agent.session["memory"]["episodic_notes"])
    persisted = json.loads(agent.session_path.read_text(encoding="utf-8"))
    assert any("alpha" in note["text"] for note in persisted["memory"]["episodic_notes"])
    assert agent.memory_index_dirty is True
    assert agent.memory_index_sync_failures[-1]["memory_type"] == "episodic_note"
    trace_text = agent.run_store.trace_path(agent.current_task_state).read_text(encoding="utf-8")
    assert "memory_index_sync_failed" in trace_text
    report = json.loads(agent.run_store.report_path(agent.current_task_state).read_text(encoding="utf-8"))
    assert report["memory_index_dirty"] is True
    assert report["memory_index_sync_failures"][-1]["memory_type"] == "episodic_note"


def test_postgres_startup_reconciliation_failure_is_explicit(tmp_path):
    indexer = FakeMemoryIndexer(fail_on={"task_summary"})

    with pytest.raises(RuntimeError, match="startup reconciliation failed"):
        build_agent(tmp_path, [], indexer=indexer)


def test_real_postgres_runtime_memory_write_when_test_database_url_is_set(tmp_path):
    database_url = os.environ.get("PICO_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("PICO_TEST_DATABASE_URL is not set")

    from pico.db.connection import PostgresConnection

    config = DatabaseConfig(memory_backend="postgres", database_url=database_url)
    workspace = build_workspace(tmp_path)
    store = SessionStore(tmp_path / ".pico" / "sessions")
    session = {
        "id": "runtime-db-session",
        "created_at": "2026-04-07T10:00:00+00:00",
        "workspace_root": workspace.repo_root,
        "history": [],
        "memory": {
            "working": {"task_summary": "Startup task", "recent_files": []},
            "episodic_notes": [{"text": "Startup note", "tags": ["startup"], "created_at": "2026-04-07T10:00:00+00:00"}],
            "file_summaries": {},
            "task": "Startup task",
            "files": [],
            "notes": [],
            "next_note_index": 1,
        },
    }
    agent = None
    workspace_fingerprint = ""
    try:
        agent = MiniAgent(
            model_client=FakeModelClient(
                [
                    '<tool>{"name":"read_file","args":{"path":"facts.txt","start":1,"end":1}}</tool>',
                    "<final>Done.</final>",
                ]
            ),
            workspace=workspace,
            session_store=store,
            session=session,
            approval_policy="auto",
            database_config=config,
        )
        workspace_fingerprint = agent.prefix_state.workspace_fingerprint
        (tmp_path / "facts.txt").write_text("runtime fact\n", encoding="utf-8")

        with PostgresConnection(config) as db:
            connection = db._require_connection()
            assert _count_memory_items(connection, workspace_fingerprint) >= 2

        assert agent.ask("Read facts.txt") == "Done."

        with PostgresConnection(config) as db:
            connection = db._require_connection()
            assert _count_memory_items(connection, workspace_fingerprint) >= 4
            assert _count_memory_embeddings(connection, workspace_fingerprint) == 0
    finally:
        if agent is not None:
            agent.close()
        if workspace_fingerprint:
            with PostgresConnection(config) as db:
                connection = db._require_connection()
                _delete_memory_rows(connection, workspace_fingerprint)
                assert _count_memory_items(connection, workspace_fingerprint) == 0
                assert _count_memory_embeddings(connection, workspace_fingerprint) == 0


def _count_memory_items(connection, workspace_fingerprint):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM memory_items WHERE workspace_fingerprint = %s",
            (workspace_fingerprint,),
        )
        return cursor.fetchone()[0]


def _count_memory_embeddings(connection, workspace_fingerprint):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT COUNT(*)
            FROM memory_embeddings
            WHERE memory_id IN (
                SELECT id FROM memory_items WHERE workspace_fingerprint = %s
            )
            """,
            (workspace_fingerprint,),
        )
        return cursor.fetchone()[0]


def _delete_memory_rows(connection, workspace_fingerprint):
    with connection.transaction():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                DELETE FROM memory_embeddings
                WHERE memory_id IN (
                    SELECT id FROM memory_items WHERE workspace_fingerprint = %s
                )
                """,
                (workspace_fingerprint,),
            )
            cursor.execute(
                "DELETE FROM memory_items WHERE workspace_fingerprint = %s",
                (workspace_fingerprint,),
            )
