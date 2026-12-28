from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

from .models import Workflow


@dataclass(slots=True)
class WorkspaceSession:
    display_name: str
    project_path: Path | None = None
    workflow: Workflow | None = None
    id: str = field(default_factory=lambda: uuid4().hex)
    load_state: str = "unloaded"
    run_state: str = "idle"
    unread_result: bool = False
    dirty: bool = False
    custom_name: bool = False
    run_events: list[dict[str, Any]] = field(default_factory=list)
    # Runtime consent only. Never restore it from user-editable project data.
    approved_full_access: set[str] = field(default_factory=set)
    node_statuses: dict[str, str] = field(default_factory=dict)
    node_durations: dict[str, float] = field(default_factory=dict)
    node_duration_history: dict[str, list[float]] = field(default_factory=dict)
    node_started_at: dict[str, float] = field(default_factory=dict)
    node_stages: dict[str, tuple[int, int, str]] = field(default_factory=dict)
    task_states: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    port_counts: dict[str, int] = field(default_factory=dict)
    # (node, port) of the last dispatch, for highlighting the edge that fired.
    last_dispatch: tuple[str, str] = ("", "")
    checkpoint: Any = None
    run_directory: Any = None
    intervention_responses: dict[str, Any] = field(default_factory=dict)
    pending_intervention: dict[str, Any] | None = None
    canvas_transform: Any = None
    horizontal_scroll: int = 0
    vertical_scroll: int = 0
    selected_object: tuple[str, str] | None = None
    undo_history: list[dict[str, Any]] = field(default_factory=list)
    redo_history: list[dict[str, Any]] = field(default_factory=list)
    history_state: dict[str, Any] | None = None
    saved_history_state: dict[str, Any] | None = None
    run_thread: Any = None
    run_worker: Any = None
    file_watcher: Any = None
    log_entries: list[dict[str, Any]] = field(default_factory=list)
    generated_file_groups: list[dict[str, Any]] = field(default_factory=list)
    active_file_node_id: str = ""
    active_file_iteration: int = 0
    stop_requested: bool = False
    # Resumable STOP already requested; the active turn is being interrupted
    # and its node/inputs will be returned to the checkpoint queue.
    stop_pending: bool = False

    @property
    def is_loaded(self) -> bool:
        return self.load_state == "loaded" and self.workflow is not None

    @property
    def path_text(self) -> str:
        return str(self.project_path) if self.project_path else "Unsaved Flow"

    @property
    def status_text(self) -> str:
        if self.stop_requested:
            return "Stopping"
        # An outstanding question takes priority over a pending stop.
        # The Flow cannot move forward until the user answers.
        if self.pending_intervention is not None and self.run_state in {
            "paused",
            "needs_attention",
        }:
            return "Paused — waiting for your reply"
        if self.stop_pending:
            return "Interrupting and saving progress"
        if self.run_state == "stopped":
            return "Stopped — ready to resume"
        if self.run_state == "running":
            return "Running"
        if self.run_state == "failed":
            return "Run error"
        if self.run_state == "paused":
            return "Paused"
        if self.unread_result:
            return "New result available"
        if not self.is_loaded:
            if self.project_path is not None and not self.project_path.exists():
                return "File not found"
            return "Unloaded"
        if self.dirty:
            return "Unsaved changes"
        if self.run_state == "completed_with_failures":
            return "Completed with failures"
        if self.run_state == "completed":
            return "Completed"
        if self.run_state == "cancelled":
            return "Stopped"
        return "Loaded"

    def registry_entry(self) -> dict[str, Any] | None:
        if self.project_path is None:
            return None
        return {
            "id": self.id,
            "path": str(self.project_path),
            "display_name": self.display_name,
            "custom_name": self.custom_name,
        }
