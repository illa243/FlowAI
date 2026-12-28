from __future__ import annotations

import inspect
import logging
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import count
from pathlib import Path
from types import TracebackType
from typing import Any

from typing_extensions import Self

from .codex_process import create_codex
from .process_guard import ProcessTreeGuard, guard_subprocess_tree

IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"})

# Maximum length of a normalized step in the activity log.
STEP_DETAIL_LIMIT = 4000
# Long detail values usually contain raw payloads such as base64 image
# data or file dumps. They rarely help with analysis and can push
# checkpoints and calibration prompts over the transport limit.
DETAIL_VALUE_LIMIT = 4000
# Heading for items already sent to the thread on a previous turn.
CARRIED_HEADER = (
    "# Already in this thread\n"
    "These items were sent earlier in this thread and are omitted here. "
    "If you need them again, read them from disk at the following paths:"
)
LOGGER = logging.getLogger(__name__)


class CodexUnavailable(RuntimeError):
    pass


class TurnInterrupted(RuntimeError):
    """An interrupted turn has an incomplete result and must not count as a success."""

    def __init__(self, message: str, *, reset_thread: bool = False) -> None:
        super().__init__(message)
        self.reset_thread = reset_thread


def codex_subprocess_environment() -> dict[str, str]:
    """Give Codex tools the same Python runtime and UTF-8 mode as FlowAI."""
    environment = os.environ
    path_key = next(
        (key for key in environment if key.upper() == "PATH"),
        "Path" if sys.platform == "win32" else "PATH",
    )
    existing = environment.get(path_key, "")
    python_dir = Path(sys.executable).resolve().parent
    python_command = python_dir / ("python.exe" if sys.platform == "win32" else "python")
    entries = [entry for entry in existing.split(os.pathsep) if entry]
    if python_command.is_file():
        entries = [
            str(python_dir),
            *(entry for entry in entries if entry.casefold() != str(python_dir).casefold()),
        ]
    return {
        path_key: os.pathsep.join(entries),
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
    }


@dataclass(slots=True)
class AgentRun:
    """Result of a single agent turn with the steps it actually took."""

    text: str
    items: list[dict[str, Any]] = field(default_factory=list)
    thread_id: str = ""
    usage: dict[str, int] = field(default_factory=dict)
    context_window: int = 0
    # Fingerprints of all items in the thread after this turn.
    delivered_inputs: dict[str, str] = field(default_factory=dict)


# In test mode, record every call so tests can verify that a second
# loop iteration resumed the same thread.
FAKE_CALLS: list[dict[str, Any]] = []
FAKE_RESPONDER: Callable[[dict[str, Any]], str] | None = None
_FAKE_THREADS = count(1)


def _clip(value: str) -> str:
    if len(value) <= STEP_DETAIL_LIMIT:
        return value
    return value[:STEP_DETAIL_LIMIT] + "…"


def _summarize_item(payload: Any, data: dict[str, Any]) -> str:
    for key in ("text", "summary", "command", "title", "name", "plan", "status"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return _clip(value.strip())
        if isinstance(value, list) and value:
            return _clip("; ".join(str(item) for item in value))
    return type(payload).__name__


def shorten_payloads(value: Any) -> Any:
    """Truncate long values while preserving their structure.

    Short paths, commands, and statuses pass through unchanged. The
    main target is base64 image data.
    """
    if isinstance(value, str):
        if len(value) <= DETAIL_VALUE_LIMIT:
            return value
        omitted = len(value) - DETAIL_VALUE_LIMIT
        unit = "character" if omitted == 1 else "characters"
        return value[:DETAIL_VALUE_LIMIT] + f"… [{omitted} {unit} omitted]"
    if isinstance(value, dict):
        return {key: shorten_payloads(item) for key, item in value.items()}
    if isinstance(value, list):
        return [shorten_payloads(item) for item in value]
    return value


def normalize_items(items: Any) -> list[dict[str, Any]]:
    """Convert SDK ThreadItems to plain dictionaries for the log and Markdown report."""
    normalized: list[dict[str, Any]] = []
    for item in items or []:
        payload = getattr(item, "root", item)
        data: dict[str, Any] = {}
        dump = getattr(payload, "model_dump", None)
        if callable(dump):
            try:
                data = dump(mode="json", exclude_none=True)
            except (TypeError, ValueError):
                data = {}
        elif isinstance(payload, dict):
            data = dict(payload)
        data = shorten_payloads(data)
        kind = data.get("type") or getattr(payload, "type", None)
        normalized.append(
            {
                "kind": str(kind or type(payload).__name__),
                "summary": _summarize_item(payload, data),
                "detail": data,
            }
        )
    return normalized


def paths_from_item(data: dict[str, Any]) -> list[str]:
    """Extract file paths touched by an agent from one normalized item."""
    found: list[str] = []
    changes = data.get("changes")
    if isinstance(changes, list):
        for change in changes:
            if not isinstance(change, dict):
                continue
            for key in ("path", "file_path", "filePath"):
                value = change.get(key)
                if isinstance(value, str) and value.strip():
                    found.append(value.strip())
    for key in ("path", "file_path", "filePath"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            found.append(value.strip())
    return list(dict.fromkeys(found))


def _file_mark(path: Path) -> str:
    """Use file size and modification time to detect replaced artifacts."""
    try:
        stat = path.stat()
    except OSError:
        return "missing"
    return f"{stat.st_size}:{stat.st_mtime_ns}"


def input_fingerprints(
    attachments: list[Path], skills: list[dict[str, str]] | None = None
) -> dict[str, str]:
    """Map each item this turn would add to the thread to its fingerprint.

    Only images and skills are embedded in context. The prompt references
    other attachments by path, so they need no fingerprint.
    """
    marks: dict[str, str] = {}
    for skill in skills or []:
        name = str(skill.get("name", "")).strip()
        raw = str(skill.get("path", "")).strip()
        if name and raw:
            marks[f"skill:{name}"] = f"{raw}|{_file_mark(Path(raw))}"
    for path in attachments:
        if path.suffix.casefold() in IMAGE_SUFFIXES and path.is_file():
            marks[f"file:{path}"] = _file_mark(path)
    return marks


def _final_response(items: list[Any]) -> str | None:
    """Mirror the SDK's final assistant response selection."""
    last_unknown_phase: str | None = None
    for item in reversed(items):
        payload = getattr(item, "root", item)
        if type(payload).__name__ != "AgentMessageThreadItem":
            continue
        text = str(getattr(payload, "text", "") or "")
        phase = getattr(payload, "phase", None)
        phase_value = str(getattr(phase, "value", phase) or "")
        if phase_value == "final_answer":
            return text
        if phase is None and last_unknown_phase is None:
            last_unknown_phase = text
    return last_unknown_phase


USAGE_FIELDS = (
    "input_tokens",
    "cached_input_tokens",
    "output_tokens",
    "reasoning_output_tokens",
    "total_tokens",
)


def usage_from_turn(result: Any) -> tuple[dict[str, int], int]:
    """Extract last-turn token usage and the context window size."""
    usage = getattr(result, "usage", None)
    if usage is None:
        return {}, 0
    breakdown = getattr(usage, "last", None)
    values: dict[str, int] = {}
    for name in USAGE_FIELDS:
        raw = getattr(breakdown, name, None)
        try:
            values[name] = int(raw)
        except (TypeError, ValueError):
            values[name] = 0
    try:
        window = int(getattr(usage, "model_context_window", 0) or 0)
    except (TypeError, ValueError):
        window = 0
    return values, window


def agent_run_from_turn(
    result: Any, thread_id: str, delivered: dict[str, str] | None = None
) -> AgentRun:
    """Convert TurnResult to AgentRun and reject interrupted turns."""
    status = getattr(result, "status", None)
    status_value = str(getattr(status, "value", status) or "")
    if status_value == "interrupted":
        raise TurnInterrupted(
            "The agent turn was interrupted before completion. The result is incomplete."
        )
    if status_value == "failed":
        error = getattr(result, "error", None)
        message = str(
            getattr(error, "message", "") or "The agent turn failed"
        )
        raise CodexUnavailable(message)
    values, window = usage_from_turn(result)
    return AgentRun(
        text=str(getattr(result, "final_response", "") or ""),
        items=normalize_items(getattr(result, "items", None)),
        thread_id=str(thread_id or ""),
        usage=values,
        context_window=window,
        delivered_inputs=dict(delivered or {}),
    )


class CodexAdapter:
    """Small compatibility layer around the official local Codex Python SDK."""

    def __init__(self) -> None:
        self._client: Any = None
        self._module: Any = None
        self._client_handle: Any = None
        self._active_turn: Any = None
        self._active_turn_lock = threading.Lock()
        self._tree_guard = ProcessTreeGuard()

    def __enter__(self) -> Self:
        if os.environ.get("FLOWAI_FAKE_CODEX") == "1":
            return self
        try:
            import openai_codex
        except ImportError as exc:
            raise CodexUnavailable(
                "openai-codex is missing. Run install.ps1 or "
                "pip install openai-codex."
            ) from exc
        self._module = openai_codex
        self._start_client()
        return self

    def _start_client(self) -> None:
        """Start a fresh app-server and attach its complete process tree."""
        if self._module is None:
            raise CodexUnavailable("Codex SDK module has not been loaded")
        config_type = getattr(self._module, "CodexConfig", None)
        config = (
            config_type(env=codex_subprocess_environment())
            if config_type is not None
            else None
        )
        self._client = create_codex(
            config=config,
            codex_module=self._module,
        )
        self._client.__enter__()
        # The low-level client accepts arbitrary JSON-RPC methods under skills/*.
        self._client_handle = getattr(self._client, "_client", None)
        # The app server leaves one node_repl.exe process behind per turn.
        # A job object cleans up the process tree even if FlowAI is terminated.
        self._tree_guard = guard_subprocess_tree(
            getattr(self._client_handle, "_proc", None)
        )

    def _close_client_safely(self) -> None:
        """Cleanup must never replace the actual node/transport error."""
        client = self._client
        self._client = None
        self._client_handle = None
        if client is not None:
            try:
                client.close()
            except Exception:
                LOGGER.warning(
                    "Codex app-server was already closed while cleaning up",
                    exc_info=True,
                )
        try:
            self._tree_guard.close()
        except Exception:
            LOGGER.warning("Could not close the Codex process tree", exc_info=True)
        self._tree_guard = ProcessTreeGuard()

    def _restart_client(self) -> None:
        """Replace an app-server whose stdout/transport disappeared."""
        self._close_client_safely()
        try:
            self._start_client()
        except Exception as exc:
            self._close_client_safely()
            raise CodexUnavailable(
                "The Codex process crashed and could not restart automatically"
            ) from exc

    def _is_transport_error(self, exc: BaseException) -> bool:
        transport_type = getattr(self._module, "TransportClosedError", None)
        return bool(
            (transport_type is not None and isinstance(exc, transport_type))
            or type(exc).__name__ == "TransportClosedError"
        )

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        with self._active_turn_lock:
            self._active_turn = None
        self._close_client_safely()

    def cancel_active(self) -> bool:
        """Interrupt the currently running Codex turn, if the SDK exposes it."""
        with self._active_turn_lock:
            turn = self._active_turn
        if turn is None or not hasattr(turn, "interrupt"):
            return False
        try:
            turn.interrupt()
        except Exception:
            LOGGER.exception("Could not interrupt the active Codex turn")
            return False
        return True

    def list_skills(self, cwd: Path | None = None) -> list[dict[str, Any]]:
        """Return the skill catalog as seen by Codex."""
        handle = self._client_handle
        if handle is None or not hasattr(handle, "request"):
            return []
        params: dict[str, Any] = {}
        if cwd is not None:
            params["cwds"] = [str(cwd)]
        try:
            payload = handle.request("skills/list", params)
        except Exception:  # noqa: BLE001 - older SDK versions do not have this method
            LOGGER.info("SDK does not support skills/list. Reading skills from disk.")
            return []
        records: list[dict[str, Any]] = []
        entries = payload.get("data") if isinstance(payload, dict) else None
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            for skill in entry.get("skills") or []:
                if isinstance(skill, dict):
                    records.append(skill)
        return records

    def set_skill_enabled(self, name: str, enabled: bool) -> bool:
        """Enable or disable a skill using the built-in Codex mechanism."""
        handle = self._client_handle
        if handle is None or not hasattr(handle, "request"):
            return False
        try:
            handle.request("skills/config/write", {"name": name, "enabled": enabled})
        except Exception:
            LOGGER.exception("Could not change the enabled state of skill %s", name)
            return False
        return True

    def _build_input(
        self,
        prompt: str,
        attachments: list[Path],
        skills: list[dict[str, str]] | None = None,
        delivered: dict[str, str] | None = None,
    ) -> Any:
        """Build multimodal input starting with pinned skills.

        `delivered` — fingerprints of items already present in this thread.
        Avoid resending them. Compaction retains user messages, so
        each redundant copy stays in context for the rest of the thread.
        """
        text_input = getattr(self._module, "TextInput", None)
        image_input = getattr(self._module, "LocalImageInput", None)
        skill_input = getattr(self._module, "SkillInput", None)
        if text_input is None:
            return prompt
        known = dict(delivered or {})
        marks = input_fingerprints(attachments, list(skills or []))
        carried: list[str] = []

        fresh_skills: list[tuple[str, str]] = []
        if skill_input is not None:
            for skill in skills or []:
                name = str(skill.get("name", "")).strip()
                path = str(skill.get("path", "")).strip()
                if not name or not path:
                    continue
                key = f"skill:{name}"
                if known.get(key) == marks.get(key):
                    carried.append(f"- skill {name} — {path}")
                else:
                    fresh_skills.append((name, path))

        fresh_images: list[Path] = []
        if image_input is not None:
            for path in attachments:
                if path.suffix.casefold() not in IMAGE_SUFFIXES or not path.is_file():
                    continue
                key = f"file:{path}"
                if known.get(key) == marks.get(key):
                    carried.append(f"- file {path}")
                else:
                    fresh_images.append(path)

        text = prompt
        if carried:
            text = f"{prompt}\n\n{CARRIED_HEADER}\n" + "\n".join(carried)

        items: list[Any] = [
            skill_input(name=name, path=path) for name, path in fresh_skills
        ]
        items.append(text_input(text))
        items.extend(image_input(str(path)) for path in fresh_images)
        if len(items) == 1:
            return text
        return items

    def run_agent(
        self,
        *,
        prompt: str,
        developer_instructions: str,
        model: str,
        sandbox: str,
        workspace: Path,
        additional_workspaces: list[Path] | None = None,
        reasoning_effort: str = "medium",
        attachments: list[Path] | None = None,
        skills: list[dict[str, str]] | None = None,
        resume_thread_id: str = "",
        delivered_inputs: dict[str, str] | None = None,
        on_activity: Callable[[dict[str, Any]], None] | None = None,
        mcp_servers: dict[str, Any] | None = None,
    ) -> AgentRun:
        allowed_efforts = {"none", "low", "medium", "high", "xhigh", "max"}
        if reasoning_effort not in allowed_efforts:
            reasoning_effort = "medium"
        attachments = list(attachments or [])
        if os.environ.get("FLOWAI_FAKE_CODEX") == "1":
            return self._fake_run(
                prompt=prompt,
                developer_instructions=developer_instructions,
                model=model,
                reasoning_effort=reasoning_effort,
                attachments=attachments,
                skills=list(skills or []),
                resume_thread_id=resume_thread_id,
                delivered_inputs=dict(delivered_inputs or {}),
                on_activity=on_activity,
            )
        if self._client is None or self._module is None:
            raise CodexUnavailable("Codex SDK has not started")

        sandbox_map = {
            "read-only": self._module.Sandbox.read_only,
            "workspace-write": self._module.Sandbox.workspace_write,
            "full-access": self._module.Sandbox.full_access,
        }
        resolved_sandbox = sandbox_map.get(sandbox, self._module.Sandbox.read_only)
        kwargs: dict[str, Any] = {
            "model": model,
            "sandbox": resolved_sandbox,
        }

        # The stable SDK guarantees model/sandbox. Newer SDKs also expose cwd and
        # reasoning configuration; pass them only when the installed signature does.
        starter = self._client.thread_start
        resuming = bool(resume_thread_id) and hasattr(self._client, "thread_resume")
        if resuming:
            starter = self._client.thread_resume
        parameters = inspect.signature(starter).parameters
        # Sandbox sets only the base policy. Without approval_mode the SDK
        # uses auto_review. An agent that hits a read-only restriction could
        # request and receive automatic approval without user input or a
        # signal to FlowAI. Keep the node's read-only boundary enforceable.
        if "approval_mode" in parameters and hasattr(self._module, "ApprovalMode"):
            approval = self._module.ApprovalMode
            kwargs["approval_mode"] = (
                approval.deny_all
                if resolved_sandbox == self._module.Sandbox.read_only
                else approval.auto_review
            )
        if "cwd" in parameters:
            kwargs["cwd"] = str(workspace)
        if "developer_instructions" in parameters and developer_instructions.strip():
            kwargs["developer_instructions"] = developer_instructions.strip()
        if "config" in parameters:
            config: dict[str, Any] = {"model_reasoning_effort": reasoning_effort}
            # A saved Flow owns exactly one writable root: the directory that
            # contains its .flowai.json. Additional folders are source material,
            # never alternate output locations.
            if mcp_servers:
                config.update(mcp_servers)
            kwargs["config"] = config
        if "model_reasoning_effort" in parameters:
            kwargs["model_reasoning_effort"] = reasoning_effort
        elif "reasoning_effort" in parameters:
            kwargs["reasoning_effort"] = reasoning_effort

        try:
            # Skip previously sent items only after a successful resume.
            # A fresh thread has no material from earlier turns.
            carried: dict[str, str] = {}
            if resuming:
                try:
                    thread = starter(resume_thread_id, **kwargs)
                    carried = dict(delivered_inputs or {})
                except Exception as exc:
                    if self._is_transport_error(exc):
                        raise
                    thread = self._client.thread_start(**kwargs)
            else:
                thread = self._client.thread_start(**kwargs)

            run_input = self._build_input(
                prompt, attachments, list(skills or []), carried
            )
            start_turn = getattr(thread, "turn", None)
            if callable(start_turn):
                turn = start_turn(run_input)
                with self._active_turn_lock:
                    self._active_turn = turn
                try:
                    result = self._consume_turn(turn, on_activity)
                finally:
                    with self._active_turn_lock:
                        if self._active_turn is turn:
                            self._active_turn = None
            else:
                # Compatibility fallback for an older SDK. It cannot be interrupted
                # mid-turn, but the runner still stops before the next node.
                result = thread.run(run_input)
            # After the turn, the thread contains both the items just sent and
            # the items we deliberately skipped because they were already present.
            return agent_run_from_turn(
                result,
                str(getattr(thread, "id", "") or ""),
                {**carried, **input_fingerprints(attachments, list(skills or []))},
            )
        except Exception as exc:
            if not self._is_transport_error(exc):
                raise
            LOGGER.warning("Codex transport closed; restarting app-server")
            self._restart_client()
            raise TurnInterrupted(
                "The Codex process crashed and restarted. Retrying the turn.",
                reset_thread=True,
            ) from exc

    def _consume_turn(
        self, turn: Any, on_activity: Callable[[dict[str, Any]], None] | None
    ) -> Any:
        """Consume a turn stream while reporting each live item."""
        from openai_codex._run import TurnResult

        stream = turn.stream()
        items: list[Any] = []
        usage = None
        completed = None
        turn_id = str(getattr(turn, "id", "") or "")
        try:
            for event in stream:
                payload = event.payload
                payload_turn_id = str(getattr(payload, "turn_id", "") or "")
                kind = type(payload).__name__
                if payload_turn_id and payload_turn_id != turn_id:
                    continue
                if kind == "ItemStartedNotification" and on_activity is not None:
                    normalized = normalize_items([payload.item])
                    if normalized:
                        entry = normalized[0]
                        on_activity(
                            {
                                "kind": entry["kind"],
                                "summary": entry["summary"],
                                "paths": paths_from_item(entry["detail"]),
                                "detail": entry["detail"],
                                "phase": "started",
                            }
                        )
                elif kind == "ItemCompletedNotification":
                    items.append(payload.item)
                    normalized = normalize_items([payload.item])
                    if normalized and on_activity is not None:
                        entry = normalized[0]
                        on_activity(
                            {
                                "kind": entry["kind"],
                                "summary": entry["summary"],
                                "paths": paths_from_item(entry["detail"]),
                                "detail": entry["detail"],
                                "phase": "completed",
                            }
                        )
                elif kind == "ThreadTokenUsageUpdatedNotification":
                    usage = payload.token_usage
                elif kind == "TurnCompletedNotification":
                    completed = payload
        finally:
            try:
                stream.close()
            except Exception:
                LOGGER.warning("Could not close a Codex turn stream", exc_info=True)
        if completed is None:
            raise CodexUnavailable("The turn ended without a turn/completed event")
        turn_data = completed.turn
        return TurnResult(
            id=turn_data.id,
            status=turn_data.status,
            error=turn_data.error,
            started_at=turn_data.started_at,
            completed_at=turn_data.completed_at,
            duration_ms=turn_data.duration_ms,
            final_response=_final_response(items),
            items=items,
            usage=usage,
        )

    @staticmethod
    def _fake_run(
        *,
        prompt: str,
        developer_instructions: str,
        model: str,
        reasoning_effort: str,
        attachments: list[Path],
        skills: list[dict[str, str]],
        resume_thread_id: str,
        delivered_inputs: dict[str, str],
        on_activity: Callable[[dict[str, Any]], None] | None,
    ) -> AgentRun:
        thread_id = resume_thread_id or f"fake-thread-{next(_FAKE_THREADS)}"
        marks = input_fingerprints(attachments, skills)
        carried = dict(delivered_inputs) if resume_thread_id else {}
        # Use the same selection as a real turn so tests see exactly
        # what the agent would receive.
        sent_files = [
            path
            for path in attachments
            if f"file:{path}" not in marks
            or carried.get(f"file:{path}") != marks[f"file:{path}"]
        ]
        sent_skills = [
            item
            for item in skills
            if carried.get(f"skill:{item.get('name', '')}")
            != marks.get(f"skill:{item.get('name', '')}")
        ]
        call = {
            "prompt": prompt,
            "developer_instructions": developer_instructions,
            "model": model,
            "reasoning_effort": reasoning_effort,
            "attachments": [str(path) for path in sent_files],
            "skills": [str(item.get("name", "")) for item in sent_skills],
            "resumed": bool(resume_thread_id),
            "thread_id": thread_id,
        }
        FAKE_CALLS.append(call)
        if on_activity is not None:
            on_activity(
                {
                    "kind": "fake",
                    "summary": "Test step",
                    "paths": [],
                    "phase": "completed",
                }
            )
        text = (
            FAKE_RESPONDER(call)
            if FAKE_RESPONDER is not None
            else f"[Test Codex: {model}]\n{prompt}"
        )
        return AgentRun(
            text=text,
            items=[{"kind": "fake", "summary": "Test step", "detail": {}}],
            thread_id=thread_id,
            usage={
                "input_tokens": len(prompt),
                "cached_input_tokens": 0,
                "output_tokens": len(text),
                "reasoning_output_tokens": 0,
                "total_tokens": len(prompt) + len(text),
            },
            context_window=400000,
            delivered_inputs={**carried, **marks},
        )


def codex_command() -> str | None:
    try:
        from codex_cli_bin import bundled_codex_path

        bundled = bundled_codex_path()
        if bundled and Path(bundled).exists():
            return str(bundled)
    except (ImportError, OSError):
        pass
    return shutil.which("codex") or shutil.which("codex.exe")


def login_status() -> tuple[bool, str]:
    command = codex_command()
    if not command:
        return False, "The codex command was not found"
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        completed = subprocess.run(
            [command, "login", "status"],
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=flags,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    message = (completed.stdout or completed.stderr).strip()
    return completed.returncode == 0, message or "Status unavailable"
