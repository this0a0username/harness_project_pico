"""Adapter between Web inputs and existing Pico runtime/CLI assembly.

This module is not responsible for HTTP routing and must not duplicate Agent
runtime business logic.
"""

import argparse

from pico.cli import DEFAULT_OLLAMA_HOST, build_agent


def build_web_agent(
    *,
    cwd: str,
    session_id: str | None = None,
    allow_write: bool = False,
    provider: str = "openai",
    model: str | None = None,
    base_url: str | None = None,
    api_style: str | None = None,
):
    """Build a Pico instance from Web-friendly parameters."""

    # Keep Web construction on the existing CLI assembly path so runtime
    # defaults, provider setup, and session restoration remain owned by cli.py.
    args = argparse.Namespace(
        cwd=cwd,
        provider=provider,
        model=model,
        host=DEFAULT_OLLAMA_HOST,
        base_url=base_url,
        api_style=api_style,
        ollama_timeout=300,
        openai_timeout=300,
        resume=session_id,
        # HTTP requests cannot answer terminal input(), so Web never uses "ask".
        approval="auto" if allow_write else "never",
        secret_env_names=[],
        max_steps=6,
        max_new_tokens=512,
        temperature=0.2,
        top_p=0.9,
    )

    return build_agent(args)
