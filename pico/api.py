"""FastAPI HTTP entry point for Pico Web access."""

import asyncio
import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from pico.run_store import RunStore
from pico.runtime import SessionStore
from pico.web_adapter import build_web_agent
from pico.workspace import WorkspaceContext


# Keep this module as the HTTP boundary; Pico runtime wiring stays outside the
# health check until the Web/API contract is introduced in a later step.
app = FastAPI(title="Pico API")

ProviderName = Literal["openai", "anthropic", "ollama"]
WORKSPACE_MARKERS = (".git", "AGENTS.md", "README.md", "pyproject.toml", "package.json")


class CreateSessionRequest(BaseModel):
    cwd: str
    provider: ProviderName = "openai"
    model: str | None = None
    base_url: str | None = None
    api_style: str | None = None


class SendMessageRequest(BaseModel):
    cwd: str
    message: str
    allow_write: bool = False
    provider: ProviderName = "openai"
    model: str | None = None
    base_url: str | None = None
    api_style: str | None = None


class WorkspaceValidationError(ValueError):
    """Raised when a path cannot be used as a Pico Web workspace."""


# Pico sessions are persisted on disk, but the in-process lock prevents two
# requests in this worker from loading and overwriting the same session at once.
_session_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


@app.get("/api/health")
def health():
    """Return the API health status."""
    # This endpoint is intentionally independent of Pico sessions or model
    # clients so it only proves that the HTTP layer is alive.
    return {"status": "ok"}


def _get_session_lock(session_id: str) -> threading.Lock:
    """Return the per-session lock for this worker process."""

    with _locks_guard:
        lock = _session_locks.get(session_id)
        if lock is None:
            lock = threading.Lock()
            _session_locks[session_id] = lock
        return lock


def _validate_cwd(cwd: str) -> str:
    """Validate a workspace path before resolving Pico storage paths."""

    path = Path(cwd)
    if not path.exists() or not path.is_dir():
        raise_invalid_workspace()
    return str(path)


def raise_invalid_workspace(cause=None):
    exception = HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"code": "INVALID_WORKSPACE", "message": "Workspace directory is invalid or unavailable."},
    )
    if cause is None:
        raise exception
    raise exception from cause


def _ensure_web_workspace(workspace):
    repo_root = Path(workspace.repo_root)
    if any((repo_root / marker).exists() for marker in WORKSPACE_MARKERS):
        return workspace
    raise WorkspaceValidationError("workspace root has no recognized project markers")


def _workspace_from_cwd(cwd: str):
    try:
        return _ensure_web_workspace(WorkspaceContext.build(_validate_cwd(cwd)))
    except WorkspaceValidationError as exc:
        raise_invalid_workspace(exc)


def _session_store(workspace) -> SessionStore:
    return SessionStore(Path(workspace.repo_root) / ".pico" / "sessions")


def _run_store(workspace) -> RunStore:
    return RunStore(Path(workspace.repo_root) / ".pico" / "runs")


def _optional_trace_value(record, key):
    value = record.get(key)
    if value in (None, ""):
        return None
    return value


def _safe_string_list(value):
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _safe_trace_path(record):
    args = record.get("args")
    if not isinstance(args, dict):
        return None
    path = args.get("path")
    return path if isinstance(path, str) and path else None


def _trace_summary(event_type, tool_name=None, path=None, status=None):
    if event_type == "tool_executed":
        summary = f"Tool {tool_name or 'unknown'}"
        if path:
            summary += f" on {path}"
        if status:
            summary += f" {status}"
        return summary
    if event_type == "run_started":
        return "Run started"
    if event_type == "prompt_built":
        return "Prompt built"
    if event_type == "model_requested":
        return "Model requested"
    if event_type == "model_parsed":
        return "Model response parsed"
    if event_type == "checkpoint_created":
        return "Checkpoint created"
    if event_type == "run_finished":
        return f"Run finished {status}" if status else "Run finished"
    return event_type.replace("_", " ") if event_type else "Trace event"


def _trace_event_for_web(record, index):
    event_type = str(record.get("event", "")).strip()
    tool_name = _optional_trace_value(record, "name")
    path = _safe_trace_path(record)
    status_value = _optional_trace_value(record, "tool_status") or _optional_trace_value(record, "status")

    event = {
        "index": index,
        "event_type": event_type,
        "summary": _trace_summary(event_type, tool_name=tool_name, path=path, status=status_value),
    }

    for source_key, target_key in (
        ("created_at", "timestamp"),
        ("duration_ms", "duration_ms"),
        ("kind", "kind"),
        ("read_only", "read_only"),
        ("risk_level", "risk_level"),
        ("tool_error_code", "tool_error_code"),
        ("workspace_changed", "workspace_changed"),
    ):
        value = _optional_trace_value(record, source_key)
        if value is not None:
            event[target_key] = value

    if tool_name:
        event["tool_name"] = tool_name
    if status_value:
        event["status"] = status_value
    if path:
        event["target_path"] = path

    affected_paths = _safe_string_list(record.get("affected_paths"))
    if affected_paths:
        event["affected_paths"] = affected_paths

    return event


def _sse_event(event_name, data):
    return f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _stream_worker(agent, message, lock, state):
    try:
        state["answer"] = agent.ask(message)
        state["succeeded"] = True
    except RuntimeError:
        state["error_kind"] = "model"
    except Exception:
        state["error_kind"] = "internal"
    finally:
        state["done"].set()
        lock.release()


async def _load_trace_records(store, run_id):
    try:
        return await asyncio.to_thread(store.load_trace, run_id)
    except FileNotFoundError:
        return []


async def _new_trace_events(store, run_id, last_emitted):
    records = await _load_trace_records(store, run_id)
    events = [
        _trace_event_for_web(record, index)
        for index, record in enumerate(records[last_emitted:], start=last_emitted)
    ]
    return events, len(records)


def _mtime_iso(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()


def _preview_from_history(history) -> str:
    for item in reversed(history or []):
        if item.get("role") != "user":
            continue
        content = str(item.get("content", ""))
        return content if len(content) <= 100 else content[:100] + "..."
    return ""


@app.post("/api/sessions", status_code=status.HTTP_201_CREATED)
def create_session(request: CreateSessionRequest):
    """Create a Pico session through the existing runtime assembly path."""

    _workspace_from_cwd(request.cwd)
    agent = build_web_agent(
        cwd=request.cwd,
        session_id=None,
        allow_write=False,
        provider=request.provider,
        model=request.model,
        base_url=request.base_url,
        api_style=request.api_style,
    )
    session = agent.session
    return {
        "session_id": session["id"],
        "created_at": session["created_at"],
        "workspace_root": session["workspace_root"],
    }


@app.get("/api/sessions")
def list_sessions(cwd: str):
    """Return lightweight session summaries for a workspace."""

    workspace = _workspace_from_cwd(cwd)
    store = _session_store(workspace)
    summaries = []
    for path in sorted(store.root.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True):
        try:
            session = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        session_id = str(session.get("id", "")).strip()
        if not session_id:
            continue
        history = session.get("history", [])
        summaries.append(
            {
                "session_id": session_id,
                "created_at": session.get("created_at"),
                "updated_at": _mtime_iso(path),
                "message_count": len(history) if isinstance(history, list) else 0,
                "preview": _preview_from_history(history if isinstance(history, list) else []),
            }
        )
    return summaries


@app.get("/api/sessions/{session_id}")
def get_session(session_id: str, cwd: str):
    """Return chat-facing session history without internal runtime state."""

    workspace = _workspace_from_cwd(cwd)
    store = _session_store(workspace)
    try:
        session = store.load(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "SESSION_NOT_FOUND", "message": "Session not found."},
        ) from exc

    messages = []
    for item in session.get("history", []):
        if item.get("role") not in {"user", "assistant"}:
            continue
        messages.append(
            {
                "role": item.get("role"),
                "content": item.get("content", ""),
                "created_at": item.get("created_at"),
            }
        )
    return {
        "session_id": session.get("id", session_id),
        "created_at": session.get("created_at"),
        "workspace_root": session.get("workspace_root"),
        "messages": messages,
    }


@app.post("/api/sessions/{session_id}/messages")
def send_message(session_id: str, request: SendMessageRequest):
    """Send one message to an existing Pico session."""

    message = request.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="Message must not be empty.")

    lock = _get_session_lock(session_id)
    if not lock.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "SESSION_BUSY", "message": "Session is already running."},
        )

    try:
        # The lock covers session restore and ask(), because both read and write
        # the same persisted session state.
        _workspace_from_cwd(request.cwd)
        agent = build_web_agent(
            cwd=request.cwd,
            session_id=session_id,
            allow_write=request.allow_write,
            provider=request.provider,
            model=request.model,
            base_url=request.base_url,
            api_style=request.api_style,
        )
        try:
            answer = agent.ask(message)
        except RuntimeError as exc:
            # Keep provider/internal details out of the HTTP response.
            print(f"model error while running session {session_id}")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={"code": "MODEL_ERROR", "message": "Model request failed."},
            ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "SESSION_NOT_FOUND", "message": "Session not found."},
        ) from exc
    finally:
        lock.release()

    state = agent.current_task_state
    return {
        "session_id": session_id,
        "run_id": state.run_id,
        "task_id": state.task_id,
        "status": state.status,
        "stop_reason": state.stop_reason or None,
        "answer": answer,
    }


@app.post("/api/sessions/{session_id}/messages/stream")
def stream_message(session_id: str, request: SendMessageRequest, http_request: Request):
    """Send one message and stream safe trace events as server-sent events."""

    message = request.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="Message must not be empty.")

    workspace = _workspace_from_cwd(request.cwd)
    store = _run_store(workspace)
    lock = _get_session_lock(session_id)
    if not lock.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "SESSION_BUSY", "message": "Session is already running."},
        )

    try:
        agent = build_web_agent(
            cwd=request.cwd,
            session_id=session_id,
            allow_write=request.allow_write,
            provider=request.provider,
            model=request.model,
            base_url=request.base_url,
            api_style=request.api_style,
        )
    except FileNotFoundError as exc:
        lock.release()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "SESSION_NOT_FOUND", "message": "Session not found."},
        ) from exc
    except Exception:
        lock.release()
        raise

    state = {"answer": None, "error_kind": None, "succeeded": False, "done": threading.Event()}
    worker = threading.Thread(
        target=_stream_worker,
        args=(agent, message, lock, state),
        daemon=True,
    )

    async def event_stream():
        try:
            worker.start()
        except Exception:
            lock.release()
            raise

        run_started = False
        run_id = None
        task_id = None
        last_emitted = 0

        while True:
            if await http_request.is_disconnected():
                return

            task_state = agent.current_task_state
            if task_state is not None and not run_started:
                run_id = task_state.run_id
                task_id = task_state.task_id
                run_started = True
                yield _sse_event("run_started", {"run_id": run_id, "task_id": task_id})

            if run_id is not None:
                events, last_emitted = await _new_trace_events(store, run_id, last_emitted)
                for event in events:
                    yield _sse_event("trace", event)

            if state["done"].is_set():
                break

            await asyncio.sleep(0.15)

        if run_id is not None:
            events, last_emitted = await _new_trace_events(store, run_id, last_emitted)
            for event in events:
                yield _sse_event("trace", event)

        if state["error_kind"] == "model":
            yield _sse_event("error", {"code": "MODEL_ERROR", "message": "Model request failed."})
            return
        if state["error_kind"] == "internal" or not state["succeeded"]:
            yield _sse_event("error", {"code": "INTERNAL_ERROR", "message": "Agent execution failed."})
            return

        task_state = agent.current_task_state
        yield _sse_event(
            "final",
            {
                "session_id": session_id,
                "run_id": task_state.run_id,
                "task_id": task_state.task_id,
                "status": task_state.status,
                "stop_reason": task_state.stop_reason or None,
                "answer": state["answer"],
            },
        )

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/api/runs/{run_id}")
def get_run(run_id: str, cwd: str):
    """Return persisted run task state and report."""

    workspace = _workspace_from_cwd(cwd)
    store = _run_store(workspace)
    try:
        task_state = store.load_task_state(run_id)
        report = store.load_report(run_id)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "RUN_NOT_FOUND", "message": "Run not found."},
        ) from exc
    return {
        "run_id": run_id,
        "task_state": task_state,
        "report": report,
    }


@app.get("/api/runs/{run_id}/trace")
def get_run_trace(run_id: str, cwd: str):
    """Return a safe timeline view of persisted run trace events."""

    workspace = _workspace_from_cwd(cwd)
    store = _run_store(workspace)
    try:
        records = store.load_trace(run_id)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "RUN_NOT_FOUND", "message": "Run not found."},
        ) from exc

    return {
        "run_id": run_id,
        "events": [_trace_event_for_web(record, index) for index, record in enumerate(records)],
    }
