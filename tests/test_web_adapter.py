import argparse

from pico.cli import DEFAULT_OLLAMA_HOST
from pico.web_adapter import build_web_agent


def capture_build_agent(monkeypatch, return_value=None):
    captured = {}
    sentinel = object() if return_value is None else return_value

    def fake_build_agent(args):
        captured["args"] = args
        return sentinel

    monkeypatch.setattr("pico.web_adapter.build_agent", fake_build_agent)
    return captured, sentinel


def test_build_web_agent_defaults_to_read_only(monkeypatch):
    captured, _ = capture_build_agent(monkeypatch)

    build_web_agent(cwd=".")

    assert captured["args"].approval == "never"


def test_build_web_agent_allows_writes_with_auto_approval(monkeypatch):
    captured, _ = capture_build_agent(monkeypatch)

    build_web_agent(cwd=".", allow_write=True)

    assert captured["args"].approval == "auto"


def test_build_web_agent_maps_session_id_to_resume(monkeypatch):
    captured, _ = capture_build_agent(monkeypatch)

    build_web_agent(cwd=".", session_id="session-test")

    assert captured["args"].resume == "session-test"


def test_build_web_agent_uses_cli_compatible_defaults(monkeypatch):
    captured, _ = capture_build_agent(monkeypatch)

    build_web_agent(cwd=".")

    args = captured["args"]
    assert isinstance(args, argparse.Namespace)
    assert args.provider == "openai"
    assert args.model is None
    assert args.host == DEFAULT_OLLAMA_HOST
    assert args.base_url is None
    assert args.api_style is None
    assert args.max_steps == 6
    assert args.max_new_tokens == 512
    assert args.temperature == 0.2
    assert args.top_p == 0.9
    assert args.ollama_timeout == 300
    assert args.openai_timeout == 300
    assert args.secret_env_names == []


def test_build_web_agent_passes_model_parameters(monkeypatch):
    captured, _ = capture_build_agent(monkeypatch)

    build_web_agent(
        cwd=".",
        provider="ollama",
        model="qwen-test",
        base_url="http://example.test",
        api_style="chat_completions",
    )

    args = captured["args"]
    assert args.provider == "ollama"
    assert args.model == "qwen-test"
    assert args.base_url == "http://example.test"
    assert args.api_style == "chat_completions"


def test_build_web_agent_returns_build_agent_result(monkeypatch):
    sentinel = object()
    _, expected = capture_build_agent(monkeypatch, return_value=sentinel)

    result = build_web_agent(cwd=".")

    assert result is expected
