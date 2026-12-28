"""Verify that read-only mode actually prevents writes.

Sandbox sets only the base policy. Omitting approval_mode causes the SDK to use
ApprovalMode.auto_review: An agent can then request permission when blocked, and
an automatic reviewer can approve without notifying the user or FlowAI.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

import openai_codex
import pytest

from flowai import codex_adapter


@pytest.fixture(autouse=True)
def _real_codex_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """This test exercises the real run_agent path.

    test_grill_ui sets FLOWAI_FAKE_CODEX at import time without clearing it,
    so a full run may leave the variable set for this test.
    """

    monkeypatch.delenv("FLOWAI_FAKE_CODEX", raising=False)


class _Turn:
    status = None
    final_response = "done"
    items: ClassVar[list[Any]] = []
    usage = None


class _Thread:
    id = "thread-1"

    def run(self, _run_input: object) -> _Turn:
        return _Turn()


class RecordingClient:
    """Record kwargs using the same signature as the real SDK."""

    def __init__(self) -> None:
        self.kwargs: dict[str, Any] = {}

    def thread_start(
        self,
        *,
        model: Any = None,
        sandbox: Any = None,
        approval_mode: Any = None,
        cwd: Any = None,
        developer_instructions: Any = None,
        config: Any = None,
    ) -> _Thread:
        self.kwargs = {
            "model": model,
            "sandbox": sandbox,
            "approval_mode": approval_mode,
            "cwd": cwd,
        }
        return _Thread()


class LegacyClient:
    """Older SDKs lack approval_mode and reject unexpected keyword arguments."""

    def __init__(self) -> None:
        self.kwargs: dict[str, Any] = {}

    def thread_start(self, *, model: Any = None, sandbox: Any = None) -> _Thread:
        self.kwargs = {"model": model, "sandbox": sandbox}
        return _Thread()


def _run(client: object, sandbox: str) -> None:
    adapter = codex_adapter.CodexAdapter()
    adapter._module = openai_codex
    adapter._client = client
    adapter.run_agent(
        prompt="Review the result",
        developer_instructions="",
        model="gpt-5.6-sol",
        sandbox=sandbox,
        workspace=Path.cwd(),
    )


def test_a_read_only_node_cannot_ask_for_an_escalation() -> None:
    client = RecordingClient()

    _run(client, "read-only")

    assert client.kwargs["sandbox"] == openai_codex.Sandbox.read_only
    assert client.kwargs["approval_mode"] == openai_codex.ApprovalMode.deny_all


def test_a_writing_node_keeps_the_automatic_reviewer() -> None:
    client = RecordingClient()

    _run(client, "workspace-write")

    assert client.kwargs["sandbox"] == openai_codex.Sandbox.workspace_write
    assert client.kwargs["approval_mode"] == openai_codex.ApprovalMode.auto_review


def test_an_unknown_sandbox_value_is_treated_as_read_only() -> None:
    """Unknown values fall back to read_only. Apply the same approval boundary."""

    client = RecordingClient()

    _run(client, "")

    assert client.kwargs["sandbox"] == openai_codex.Sandbox.read_only
    assert client.kwargs["approval_mode"] == openai_codex.ApprovalMode.deny_all


def test_an_sdk_without_approval_mode_is_left_alone() -> None:
    client = LegacyClient()

    _run(client, "read-only")

    assert "approval_mode" not in client.kwargs
    assert client.kwargs["sandbox"] == openai_codex.Sandbox.read_only
