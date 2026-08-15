import json
import os
import time
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from pico import api
from pico.api import app


class FakeTaskState:
    run_id = "run-test"
    task_id = "task-test"
    status = "completed"
    stop_reason = "final_answer_returned"


class FakeAgent:
    session = {
        "id": "session-test",
        "created_at": "2026-08-14T00:00:00",
        "workspace_root": "H:/coding/PICO",
    }

    def __init__(self, answer="world", error=None):
        self.answer = answer
        self.error = error
        self.messages = []
        self.current_task_state = FakeTaskState()

    def ask(self, message):
        self.messages.append(message)
        if self.error:
            raise self.error
        return self.answer


def client():
    return TestClient(app)


@pytest.fixture
def tmp_workspace_root(monkeypatch):
    def fake_workspace_from_cwd(cwd):
        return SimpleNamespace(repo_root=api._validate_cwd(cwd))

    monkeypatch.setattr(api, "_workspace_from_cwd", fake_workspace_from_cwd)


def test_health_returns_ok():
    test_client = client()

    response = test_client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_create_session_uses_web_adapter(monkeypatch):
    captured = {}

    def fake_build_web_agent(**kwargs):
        captured.update(kwargs)
        return FakeAgent()

    monkeypatch.setattr(api, "build_web_agent", fake_build_web_agent)

    response = client().post(
        "/api/sessions",
        json={"cwd": ".", "provider": "ollama", "model": "qwen-test"},
    )

    assert response.status_code == 201
    assert response.json() == {
        "session_id": "session-test",
        "created_at": "2026-08-14T00:00:00",
        "workspace_root": "H:/coding/PICO",
    }
    assert captured["session_id"] is None
    assert captured["allow_write"] is False
    assert captured["provider"] == "ollama"
    assert captured["model"] == "qwen-test"


def test_send_message_returns_agent_answer(monkeypatch):
    captured = {}
    agent = FakeAgent(answer="world")

    def fake_build_web_agent(**kwargs):
        captured.update(kwargs)
        return agent

    monkeypatch.setattr(api, "build_web_agent", fake_build_web_agent)

    response = client().post(
        "/api/sessions/session-test/messages",
        json={"cwd": ".", "message": "hello", "allow_write": True},
    )

    assert response.status_code == 200
    assert response.json() == {
        "session_id": "session-test",
        "run_id": "run-test",
        "task_id": "task-test",
        "status": "completed",
        "stop_reason": "final_answer_returned",
        "answer": "world",
    }
    assert captured["session_id"] == "session-test"
    assert captured["allow_write"] is True
    assert agent.messages == ["hello"]


def test_send_message_defaults_to_read_only(monkeypatch):
    captured = {}

    def fake_build_web_agent(**kwargs):
        captured.update(kwargs)
        return FakeAgent()

    monkeypatch.setattr(api, "build_web_agent", fake_build_web_agent)

    response = client().post(
        "/api/sessions/session-test/messages",
        json={"cwd": ".", "message": "hello"},
    )

    assert response.status_code == 200
    assert captured["allow_write"] is False


def test_send_message_passes_allow_write(monkeypatch):
    captured = {}

    def fake_build_web_agent(**kwargs):
        captured.update(kwargs)
        return FakeAgent()

    monkeypatch.setattr(api, "build_web_agent", fake_build_web_agent)

    response = client().post(
        "/api/sessions/session-test/messages",
        json={"cwd": ".", "message": "hello", "allow_write": True},
    )

    assert response.status_code == 200
    assert captured["allow_write"] is True


def test_send_message_returns_404_for_missing_session(monkeypatch):
    def fake_build_web_agent(**kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(api, "build_web_agent", fake_build_web_agent)

    response = client().post(
        "/api/sessions/missing-session/messages",
        json={"cwd": ".", "message": "hello"},
    )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "SESSION_NOT_FOUND"


def test_send_message_returns_502_for_model_error(monkeypatch):
    def fake_build_web_agent(**kwargs):
        return FakeAgent(error=RuntimeError("secret/internal detail"))

    monkeypatch.setattr(api, "build_web_agent", fake_build_web_agent)

    response = client().post(
        "/api/sessions/session-test/messages",
        json={"cwd": ".", "message": "hello"},
    )

    assert response.status_code == 502
    body = response.json()
    assert body["detail"]["code"] == "MODEL_ERROR"
    assert "secret/internal detail" not in response.text


def test_send_message_returns_409_when_session_is_busy(monkeypatch):
    lock = api._get_session_lock("session-busy")
    assert lock.acquire(blocking=False)
    try:
        response = client().post(
            "/api/sessions/session-busy/messages",
            json={"cwd": ".", "message": "hello"},
        )
    finally:
        lock.release()

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "SESSION_BUSY"


def test_send_message_releases_lock_after_error(monkeypatch):
    calls = 0

    def fake_build_web_agent(**kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return FakeAgent(error=RuntimeError("secret/internal detail"))
        return FakeAgent(answer="recovered")

    monkeypatch.setattr(api, "build_web_agent", fake_build_web_agent)
    test_client = client()

    first = test_client.post(
        "/api/sessions/session-test/messages",
        json={"cwd": ".", "message": "hello"},
    )
    second = test_client.post(
        "/api/sessions/session-test/messages",
        json={"cwd": ".", "message": "again"},
    )

    assert first.status_code == 502
    assert second.status_code == 200
    assert second.json()["answer"] == "recovered"


def test_send_message_rejects_blank_message(monkeypatch):
    called = False

    def fake_build_web_agent(**kwargs):
        nonlocal called
        called = True
        return FakeAgent()

    monkeypatch.setattr(api, "build_web_agent", fake_build_web_agent)

    response = client().post(
        "/api/sessions/session-test/messages",
        json={"cwd": ".", "message": "   "},
    )

    assert response.status_code == 422
    assert called is False


def write_session(workspace, session_id, history=None, memory=None, mtime=None):
    sessions_dir = workspace / ".pico" / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    path = sessions_dir / f"{session_id}.json"
    payload = {
        "id": session_id,
        "created_at": f"2026-08-14T00:00:00-{session_id}",
        "workspace_root": str(workspace),
        "history": history or [],
    }
    if memory is not None:
        payload["memory"] = memory
    path.write_text(json.dumps(payload), encoding="utf-8")
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


def test_list_sessions_returns_summaries_sorted_by_mtime(tmp_path, tmp_workspace_root):
    older = time.time() - 20
    newer = time.time() - 10
    write_session(
        tmp_path,
        "session-old",
        history=[{"role": "user", "content": "older request"}, {"role": "assistant", "content": "ok"}],
        mtime=older,
    )
    write_session(
        tmp_path,
        "session-new",
        history=[
            {"role": "user", "content": "first request"},
            {"role": "tool", "content": "internal"},
            {"role": "user", "content": "newer request"},
        ],
        memory={"secret_internal_state": "do-not-return"},
        mtime=newer,
    )

    response = client().get("/api/sessions", params={"cwd": str(tmp_path)})

    assert response.status_code == 200
    body = response.json()
    assert [item["session_id"] for item in body] == ["session-new", "session-old"]
    assert body[0]["message_count"] == 3
    assert body[0]["preview"] == "newer request"
    assert "memory" not in body[0]


def test_list_sessions_returns_empty_list_for_workspace_without_sessions(tmp_path, tmp_workspace_root):
    response = client().get("/api/sessions", params={"cwd": str(tmp_path)})

    assert response.status_code == 200
    assert response.json() == []


def test_get_session_returns_chat_messages_only(tmp_path, tmp_workspace_root):
    write_session(
        tmp_path,
        "session-test",
        history=[
            {"role": "user", "content": "hello", "created_at": "2026-08-14T00:00:01"},
            {"role": "tool", "content": "secret tool output", "args": {"path": "secret.txt"}},
            {"role": "assistant", "content": "world", "created_at": "2026-08-14T00:00:02"},
        ],
        memory={"secret_internal_state": "do-not-return"},
    )

    response = client().get("/api/sessions/session-test", params={"cwd": str(tmp_path)})

    assert response.status_code == 200
    assert response.json() == {
        "session_id": "session-test",
        "created_at": "2026-08-14T00:00:00-session-test",
        "workspace_root": str(tmp_path),
        "messages": [
            {"role": "user", "content": "hello", "created_at": "2026-08-14T00:00:01"},
            {"role": "assistant", "content": "world", "created_at": "2026-08-14T00:00:02"},
        ],
    }
    assert "secret tool output" not in response.text
    assert "secret_internal_state" not in response.text


def test_get_session_returns_404_when_missing(tmp_path, tmp_workspace_root):
    response = client().get("/api/sessions/missing-session", params={"cwd": str(tmp_path)})

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "SESSION_NOT_FOUND"


def test_get_run_returns_task_state_and_report(tmp_path, tmp_workspace_root):
    run_id = "run-test"
    run_dir = tmp_path / ".pico" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    task_state = {"run_id": run_id, "task_id": "task-test", "status": "completed"}
    report = {"final_answer": "done", "status": "completed"}
    (run_dir / "task_state.json").write_text(json.dumps(task_state), encoding="utf-8")
    (run_dir / "report.json").write_text(json.dumps(report), encoding="utf-8")

    response = client().get(f"/api/runs/{run_id}", params={"cwd": str(tmp_path)})

    assert response.status_code == 200
    assert response.json() == {
        "run_id": run_id,
        "task_state": task_state,
        "report": report,
    }


def test_get_run_returns_404_when_missing(tmp_path, tmp_workspace_root):
    response = client().get("/api/runs/missing-run", params={"cwd": str(tmp_path)})

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "RUN_NOT_FOUND"


def write_trace(workspace, run_id, events):
    run_dir = workspace / ".pico" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    trace_path = run_dir / "trace.jsonl"
    trace_path.write_text(
        "".join(json.dumps(event) + "\n" for event in events),
        encoding="utf-8",
    )
    return trace_path


def append_trace_events(workspace, run_id, events):
    run_dir = workspace / ".pico" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    trace_path = run_dir / "trace.jsonl"
    with trace_path.open("a", encoding="utf-8") as handle:
        for event in events:
            handle.write(json.dumps(event))
            handle.write("\n")
    return trace_path


def parse_sse_events(text):
    events = []
    for block in text.strip().split("\n\n"):
        event_name = ""
        data = ""
        for line in block.splitlines():
            if line.startswith("event: "):
                event_name = line.removeprefix("event: ")
            elif line.startswith("data: "):
                data = line.removeprefix("data: ")
        if event_name:
            events.append({"event": event_name, "data": json.loads(data)})
    return events


class FakeStreamingAgent:
    session = FakeAgent.session

    def __init__(self, workspace, batches, answer="streamed answer", error=None):
        self.workspace = workspace
        self.batches = batches
        self.answer = answer
        self.error = error
        self.current_task_state = None

    def ask(self, message):
        self.current_task_state = FakeTaskState()
        for batch in self.batches:
            append_trace_events(self.workspace, self.current_task_state.run_id, batch)
            time.sleep(0.02)
        if self.error:
            raise self.error
        return self.answer


def test_get_run_trace_returns_safe_timeline_events(tmp_path, tmp_workspace_root):
    run_id = "run-test"
    write_trace(
        tmp_path,
        run_id,
        [
            {
                "event": "run_started",
                "created_at": "2026-08-14T00:00:00+00:00",
                "task_id": "task-test",
                "user_request": "secret prompt should not be exposed",
            },
            {
                "event": "tool_executed",
                "created_at": "2026-08-14T00:00:01+00:00",
                "duration_ms": 12,
                "name": "read_file",
                "args": {"path": "pico/runtime.py", "start": 1, "end": 20},
                "result": "complete file contents should not be exposed",
                "tool_status": "ok",
                "read_only": True,
                "risk_level": "low",
                "affected_paths": ["pico/runtime.py"],
            },
            {
                "event": "run_finished",
                "created_at": "2026-08-14T00:00:02+00:00",
                "status": "completed",
                "stop_reason": "final_answer_returned",
                "final_answer": "full assistant answer should not be exposed",
            },
        ],
    )

    response = client().get(f"/api/runs/{run_id}/trace", params={"cwd": str(tmp_path)})

    assert response.status_code == 200
    assert response.json() == {
        "run_id": run_id,
        "events": [
            {
                "index": 0,
                "event_type": "run_started",
                "summary": "Run started",
                "timestamp": "2026-08-14T00:00:00+00:00",
            },
            {
                "index": 1,
                "event_type": "tool_executed",
                "summary": "Tool read_file on pico/runtime.py ok",
                "timestamp": "2026-08-14T00:00:01+00:00",
                "duration_ms": 12,
                "read_only": True,
                "risk_level": "low",
                "tool_name": "read_file",
                "status": "ok",
                "target_path": "pico/runtime.py",
                "affected_paths": ["pico/runtime.py"],
            },
            {
                "index": 2,
                "event_type": "run_finished",
                "summary": "Run finished completed",
                "timestamp": "2026-08-14T00:00:02+00:00",
                "status": "completed",
            },
        ],
    }
    assert "secret prompt should not be exposed" not in response.text
    assert "complete file contents should not be exposed" not in response.text
    assert "full assistant answer should not be exposed" not in response.text
    assert '"args"' not in response.text
    assert '"result"' not in response.text
    assert '"final_answer"' not in response.text


def test_get_run_trace_filters_sensitive_fields(tmp_path, tmp_workspace_root):
    run_id = "run-secret"
    write_trace(
        tmp_path,
        run_id,
        [
            {
                "event": "tool_executed",
                "created_at": "2026-08-14T00:00:01+00:00",
                "name": "run_shell",
                "args": {
                    "command": "curl -H 'Authorization: Bearer sk-secret-token' https://example.invalid",
                    "api_key": "sk-secret-token",
                },
                "result": "stdout with sk-secret-token",
                "prompt": "private model prompt",
                "headers": {"Authorization": "Bearer sk-secret-token"},
                "secret": "sk-secret-token",
                "tool_status": "error",
            }
        ],
    )

    response = client().get(f"/api/runs/{run_id}/trace", params={"cwd": str(tmp_path)})

    assert response.status_code == 200
    body = response.json()
    assert body["events"] == [
        {
            "index": 0,
            "event_type": "tool_executed",
            "summary": "Tool run_shell error",
            "timestamp": "2026-08-14T00:00:01+00:00",
            "tool_name": "run_shell",
            "status": "error",
        }
    ]
    assert "Authorization" not in response.text
    assert "sk-secret-token" not in response.text
    assert "private model prompt" not in response.text
    assert "stdout with" not in response.text
    assert "command" not in response.text


def test_get_run_trace_returns_404_when_missing(tmp_path, tmp_workspace_root):
    response = client().get("/api/runs/missing-run/trace", params={"cwd": str(tmp_path)})

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "RUN_NOT_FOUND"


def test_get_run_trace_rejects_invalid_workspace(monkeypatch, tmp_path):
    workspace = SimpleNamespace(repo_root=tmp_path)
    monkeypatch.setattr(api.WorkspaceContext, "build", lambda cwd: workspace)

    response = client().get("/api/runs/run-test/trace", params={"cwd": str(tmp_path)})

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_WORKSPACE"


def test_stream_message_returns_trace_and_final_in_order(monkeypatch, tmp_path, tmp_workspace_root):
    agent = FakeStreamingAgent(
        tmp_path,
        [
            [{"event": "run_started", "created_at": "2026-08-14T00:00:00+00:00"}],
            [
                {
                    "event": "tool_executed",
                    "created_at": "2026-08-14T00:00:01+00:00",
                    "duration_ms": 12,
                    "name": "read_file",
                    "args": {"path": "pico/runtime.py"},
                    "result": "file contents stay private",
                    "tool_status": "ok",
                }
            ],
        ],
    )
    monkeypatch.setattr(api, "build_web_agent", lambda **kwargs: agent)

    response = client().post(
        "/api/sessions/session-stream/messages/stream",
        json={"cwd": str(tmp_path), "message": "hello"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = parse_sse_events(response.text)
    assert [event["event"] for event in events] == ["run_started", "trace", "trace", "final"]
    assert events[0]["data"] == {"run_id": "run-test", "task_id": "task-test"}
    assert events[1]["data"]["index"] == 0
    assert events[2]["data"]["index"] == 1
    assert events[2]["data"]["tool_name"] == "read_file"
    assert events[2]["data"]["target_path"] == "pico/runtime.py"
    assert events[-1]["data"] == {
        "session_id": "session-stream",
        "run_id": "run-test",
        "task_id": "task-test",
        "status": "completed",
        "stop_reason": "final_answer_returned",
        "answer": "streamed answer",
    }


def test_stream_message_does_not_duplicate_trace_events(monkeypatch, tmp_path, tmp_workspace_root):
    agent = FakeStreamingAgent(
        tmp_path,
        [
            [{"event": "model_requested", "created_at": "2026-08-14T00:00:00+00:00"}],
            [{"event": "model_parsed", "created_at": "2026-08-14T00:00:01+00:00", "kind": "tool"}],
            [
                {
                    "event": "tool_executed",
                    "created_at": "2026-08-14T00:00:02+00:00",
                    "name": "read_file",
                    "args": {"path": "one.py"},
                    "tool_status": "ok",
                },
                {"event": "run_finished", "created_at": "2026-08-14T00:00:03+00:00", "status": "completed"},
            ],
        ],
    )
    monkeypatch.setattr(api, "build_web_agent", lambda **kwargs: agent)

    response = client().post(
        "/api/sessions/session-stream-dedup/messages/stream",
        json={"cwd": str(tmp_path), "message": "hello"},
    )

    trace_events = [event["data"] for event in parse_sse_events(response.text) if event["event"] == "trace"]
    assert [event["index"] for event in trace_events] == [0, 1, 2, 3]


def test_stream_message_filters_sensitive_trace_fields(monkeypatch, tmp_path, tmp_workspace_root):
    agent = FakeStreamingAgent(
        tmp_path,
        [
            [
                {
                    "event": "tool_executed",
                    "created_at": "2026-08-14T00:00:00+00:00",
                    "name": "run_shell",
                    "args": {
                        "command": "curl -H 'Authorization: Bearer sk-secret-token'",
                        "api_key": "sk-secret-token",
                    },
                    "result": "stdout with sk-secret-token",
                    "prompt_metadata": {"secret_env_names": ["OPENAI_API_KEY"]},
                    "Authorization": "Bearer sk-secret-token",
                    "secret": "sk-secret-token",
                    "tool_status": "error",
                }
            ]
        ],
    )
    monkeypatch.setattr(api, "build_web_agent", lambda **kwargs: agent)

    response = client().post(
        "/api/sessions/session-stream-secret/messages/stream",
        json={"cwd": str(tmp_path), "message": "hello"},
    )

    assert response.status_code == 200
    assert "sk-secret-token" not in response.text
    assert "Authorization" not in response.text
    assert "stdout with" not in response.text
    assert "prompt_metadata" not in response.text
    assert '"args"' not in response.text
    assert '"result"' not in response.text


def test_stream_message_returns_safe_model_error(monkeypatch, tmp_path, tmp_workspace_root):
    agent = FakeStreamingAgent(
        tmp_path,
        [[{"event": "model_requested", "created_at": "2026-08-14T00:00:00+00:00"}]],
        error=RuntimeError("provider secret error sk-secret-token"),
    )
    monkeypatch.setattr(api, "build_web_agent", lambda **kwargs: agent)

    response = client().post(
        "/api/sessions/session-stream-error/messages/stream",
        json={"cwd": str(tmp_path), "message": "hello"},
    )

    events = parse_sse_events(response.text)
    assert events[-1] == {
        "event": "error",
        "data": {"code": "MODEL_ERROR", "message": "Model request failed."},
    }
    assert "provider secret error" not in response.text
    assert "sk-secret-token" not in response.text


def test_stream_message_build_internal_error_releases_lock(monkeypatch, tmp_path, tmp_workspace_root):
    session_id = "session-stream-build-error"

    def fake_build_web_agent(**kwargs):
        raise ValueError("internal build failure")

    monkeypatch.setattr(api, "build_web_agent", fake_build_web_agent)

    with pytest.raises(ValueError, match="internal build failure"):
        client().post(
            f"/api/sessions/{session_id}/messages/stream",
            json={"cwd": str(tmp_path), "message": "hello"},
        )

    lock = api._get_session_lock(session_id)
    assert lock.acquire(blocking=False)
    lock.release()


def test_stream_message_thread_start_error_releases_lock(monkeypatch, tmp_path, tmp_workspace_root):
    session_id = "session-stream-start-error"
    monkeypatch.setattr(api, "build_web_agent", lambda **kwargs: FakeStreamingAgent(tmp_path, []))

    class BrokenThread:
        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            raise RuntimeError("thread start failed")

    monkeypatch.setattr(api.threading, "Thread", BrokenThread)

    with pytest.raises(RuntimeError, match="thread start failed"):
        client().post(
            f"/api/sessions/{session_id}/messages/stream",
            json={"cwd": str(tmp_path), "message": "hello"},
        )

    lock = api._get_session_lock(session_id)
    assert lock.acquire(blocking=False)
    lock.release()


def test_stream_message_internal_worker_error_does_not_send_final(monkeypatch, tmp_path, tmp_workspace_root):
    agent = FakeStreamingAgent(
        tmp_path,
        [[{"event": "model_requested", "created_at": "2026-08-14T00:00:00+00:00"}]],
        error=ValueError("sensitive internal detail"),
    )
    monkeypatch.setattr(api, "build_web_agent", lambda **kwargs: agent)

    response = client().post(
        "/api/sessions/session-stream-internal-error/messages/stream",
        json={"cwd": str(tmp_path), "message": "hello"},
    )

    events = parse_sse_events(response.text)
    assert events[-1] == {
        "event": "error",
        "data": {"code": "INTERNAL_ERROR", "message": "Agent execution failed."},
    }
    assert "event: final" not in response.text
    assert "sensitive internal detail" not in response.text


def test_stream_message_returns_409_when_session_is_busy(tmp_path, tmp_workspace_root):
    lock = api._get_session_lock("session-stream-busy")
    assert lock.acquire(blocking=False)
    try:
        response = client().post(
            "/api/sessions/session-stream-busy/messages/stream",
            json={"cwd": str(tmp_path), "message": "hello"},
        )
    finally:
        lock.release()

    assert response.status_code == 409
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["detail"]["code"] == "SESSION_BUSY"


def test_stream_message_returns_404_before_stream_when_session_missing(monkeypatch, tmp_path, tmp_workspace_root):
    def fake_build_web_agent(**kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(api, "build_web_agent", fake_build_web_agent)

    response = client().post(
        "/api/sessions/missing-stream/messages/stream",
        json={"cwd": str(tmp_path), "message": "hello"},
    )

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["detail"]["code"] == "SESSION_NOT_FOUND"


def test_stream_message_rejects_invalid_workspace(monkeypatch, tmp_path):
    workspace = SimpleNamespace(repo_root=tmp_path)
    monkeypatch.setattr(api.WorkspaceContext, "build", lambda cwd: workspace)

    response = client().post(
        "/api/sessions/session-stream/messages/stream",
        json={"cwd": str(tmp_path), "message": "hello"},
    )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_WORKSPACE"


def test_read_api_rejects_missing_cwd(tmp_path, tmp_workspace_root):
    missing = tmp_path / "missing"

    response = client().get("/api/sessions", params={"cwd": str(missing)})

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_WORKSPACE"


def test_read_api_rejects_file_cwd(tmp_path, tmp_workspace_root):
    file_path = tmp_path / "workspace.txt"
    file_path.write_text("not a directory", encoding="utf-8")

    response = client().get("/api/sessions", params={"cwd": str(file_path)})

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_WORKSPACE"


def test_read_api_rejects_directory_without_workspace_markers(monkeypatch, tmp_path):
    workspace = SimpleNamespace(repo_root=tmp_path)
    monkeypatch.setattr(api.WorkspaceContext, "build", lambda cwd: workspace)

    response = client().get("/api/sessions", params={"cwd": str(tmp_path)})

    assert response.status_code == 400
    assert response.json()["detail"] == {
        "code": "INVALID_WORKSPACE",
        "message": "Workspace directory is invalid or unavailable.",
    }


def test_read_api_accepts_workspace_with_project_marker(monkeypatch, tmp_path):
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'demo'\n", encoding="utf-8")
    workspace = SimpleNamespace(repo_root=tmp_path)
    monkeypatch.setattr(api.WorkspaceContext, "build", lambda cwd: workspace)

    response = client().get("/api/sessions", params={"cwd": str(tmp_path)})

    assert response.status_code == 200
    assert response.json() == []


def test_workspace_internal_errors_are_not_mapped_to_invalid_workspace(monkeypatch, tmp_path):
    def raise_internal_error(cwd):
        raise RuntimeError("internal workspace failure")

    monkeypatch.setattr(api.WorkspaceContext, "build", raise_internal_error)

    with pytest.raises(RuntimeError, match="internal workspace failure"):
        api._workspace_from_cwd(str(tmp_path))


def test_list_sessions_does_not_expose_memory(tmp_path, tmp_workspace_root):
    write_session(
        tmp_path,
        "session-secret",
        history=[{"role": "user", "content": "hello"}],
        memory={"secret_internal_state": "do-not-return"},
    )

    response = client().get("/api/sessions", params={"cwd": str(tmp_path)})

    assert response.status_code == 200
    assert "secret_internal_state" not in response.text
    assert "do-not-return" not in response.text
