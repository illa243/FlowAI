from __future__ import annotations

import copy
import json
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .calibration import NodeOptimizationReview, parse_report, save_report
from .codex_adapter import CodexAdapter, TurnInterrupted
from .models import (
    AGENT_KINDS,
    DEFAULT_PORT,
    NEVER_SEEDED,
    RESULT_PORTS,
    FlowNode,
    Workflow,
    WorkflowIndex,
    managed_task_title,
    normalize_managed_tasks,
)
from .project_layout import ARTIFACTS_DIR, REPORTS_DIR, local_output_path
from .quality_control import (
    OperationIntentError,
    QAContractError,
    build_retry_contract,
    normalize_task_review,
    operation_progress_from_activity,
    protected_artifact_regressions,
    task_review_contract_rules,
    validate_operation_intent,
)
from .quality_control import (
    payload_hash as quality_payload_hash,
)
from .runtime_state import (
    JsonArtifactCache,
    atomic_write_json,
    diff_workspace,
    qa_packet,
    snapshot_workspace,
    write_audit_report,
    write_versioned_attempt_manifest,
)
from .runtime_state import (
    file_sha256 as runtime_file_sha256,
)
from .skills import catalogue_text, list_skills, skills_used
from .templating import (
    PLACEHOLDER,
    extract_json,
    render_template,
    resolve_path,
    safe_eval,
    stringify,
)
from .ui_workflow import (
    PhotoshopAutomation,
    PhotoshopAutomationError,
    ReferenceAnalysisCacheError,
    append_ui_learning,
    blocking_defect_ids,
    find_ui_plan,
    find_variants,
    has_non_overridable_issues,
    normalize_confirmation_mode,
    normalize_confirmation_ports,
    normalize_ui_tasks,
    payload_sha256,
    validate_declared_output_paths,
    validate_reference_analysis_cache,
    verify_variant_manifest,
    workspace_child,
)
from .work_review import PROTOCOL_NAME, REPORT_NAME, WorkReviewProtocol

EventCallback = Callable[[dict[str, Any]], None]
LOGGER = logging.getLogger(__name__)

# Guard against infinite loops when Result limits are too generous.
MAX_STEPS = 200

# Characters of step data per node for the Optimizer. The Codex
# transport allows 1 MiB per call, shared across several nodes.
CALIBRATION_STEPS_BUDGET = 150_000
AGENT_INPUT_CHARACTER_LIMIT = 900_000
# Limit each substituted value. Prompts combine many parts, and a
# single part can consume the entire transport budget. One node's
# output once produced a prompt of 3.38 million characters.
PROMPT_VALUE_CHARACTER_LIMIT = 120_000
# Warn at this fraction of the limit while there is still room to grow.
CONTEXT_BUDGET_WARNING_RATIO = 0.6


class WorkflowError(RuntimeError):
    pass


class RunCancelled(RuntimeError):
    pass


class RunStopped(RuntimeError):
    """The current node was interrupted, requeued and can be resumed."""



class InterventionRequired(RuntimeError):
    def __init__(self, request: dict[str, Any]) -> None:
        super().__init__(
            str(request.get("question") or "User input required")
        )
        self.request = request


@dataclass(slots=True)
class NodeResult:
    node_id: str
    status: str
    text: str = ""
    data: Any = field(default_factory=dict)
    error: str = ""
    started_at: str = ""
    finished_at: str = ""
    duration_seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "status": self.status,
            "text": self.text,
            "data": self.data,
            "error": self.error,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_seconds": self.duration_seconds,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> NodeResult:
        return cls(
            node_id=str(raw.get("node_id", "")),
            status=str(raw.get("status", "")),
            text=str(raw.get("text", "")),
            data=raw.get("data", {}),
            error=str(raw.get("error", "")),
            started_at=str(raw.get("started_at", "")),
            finished_at=str(raw.get("finished_at", "")),
            duration_seconds=float(raw.get("duration_seconds", 0.0)),
        )


_SCALAR_TYPES = frozenset({str, int, float, bool, type(None)})


def _copy_event_data(value: Any, memo: dict[int, Any] | None = None) -> Any:
    """Detach nested payloads once per object, leaving JSON scalars in place."""
    kind = type(value)
    if kind in _SCALAR_TYPES:
        return value
    if kind is not dict and kind is not list:
        return copy.deepcopy(value, memo)
    if memo is None:
        memo = {}
    key = id(value)
    if key in memo:
        return memo[key]
    detached = value.copy()
    memo[key] = detached
    entries = value.items() if kind is dict else enumerate(value)
    for name, item in entries:
        if type(item) not in _SCALAR_TYPES:
            detached[name] = _copy_event_data(item, memo)
    return detached


class _CheckpointSnapshot(dict[str, Any]):
    """Complete in-process state, already detached by the producing runner."""

    __slots__ = ()


@dataclass
class RunCheckpoint:
    """Capture the full run state so a Flow can resume after intervention.

    A loop can run a completed node again. Save the scheduler state
    alongside the results to preserve the next step.
    """

    started: bool = False
    steps: int = 0
    queue: list[str] = field(default_factory=list)
    pending_inputs: dict[str, dict[str, Any]] = field(default_factory=dict)
    port_counts: dict[str, int] = field(default_factory=dict)
    limit_grants: dict[str, int] = field(default_factory=dict)
    thread_ids: dict[str, str] = field(default_factory=dict)
    # thread_id → fingerprints of attachments and skills already in this thread.
    thread_inputs: dict[str, dict[str, str]] = field(default_factory=dict)
    iterations: dict[str, int] = field(default_factory=dict)
    outputs: dict[str, dict[str, Any]] = field(default_factory=dict)
    history: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    protocol_records: dict[str, list[str]] = field(default_factory=dict)
    protocol_path: str = ""
    task_progress: dict[str, dict[str, Any]] = field(default_factory=dict)
    task_attempts: dict[str, int] = field(default_factory=dict)
    task_transition_receipts: dict[str, dict[str, Any]] = field(
        default_factory=dict
    )
    user_requirements: dict[str, list[str]] = field(default_factory=dict)
    calibration_attempts: dict[str, int] = field(default_factory=dict)
    protocol_steps: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    ui_plan_snapshots: dict[str, dict[str, Any]] = field(default_factory=dict)
    result_drafts: dict[str, dict[str, Any]] = field(default_factory=dict)
    retry_guards: dict[str, dict[str, Any]] = field(default_factory=dict)
    learning_event_ids: list[str] = field(default_factory=list)
    photoshop_reports: dict[str, dict[str, Any]] = field(default_factory=dict)
    variant_manifests: dict[str, dict[str, Any]] = field(default_factory=dict)
    checkpoint_version: int = 2
    saved_at: str = ""
    run_state: str = "idle"
    active_node_id: str = ""
    active_inputs: dict[str, Any] = field(default_factory=dict)
    active_operation: dict[str, Any] = field(default_factory=dict)
    event_cursor: int = 0
    qa_scores: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    retry_contracts: dict[str, dict[str, Any]] = field(default_factory=dict)
    file_ledgers: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    prompt_cache_keys: dict[str, str] = field(default_factory=dict)
    qa_cache_keys: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "started": self.started,
            "steps": self.steps,
            "queue": list(self.queue),
            "pending_inputs": self.pending_inputs,
            "port_counts": dict(self.port_counts),
            "limit_grants": dict(self.limit_grants),
            "thread_ids": dict(self.thread_ids),
            "thread_inputs": {
                str(key): dict(value)
                for key, value in self.thread_inputs.items()
                if isinstance(value, dict)
            },
            "iterations": dict(self.iterations),
            "outputs": self.outputs,
            "history": self.history,
            "protocol_records": self.protocol_records,
            "protocol_path": self.protocol_path,
            "task_progress": self.task_progress,
            "task_attempts": dict(self.task_attempts),
            "task_transition_receipts": {
                str(key): dict(value)
                for key, value in self.task_transition_receipts.items()
                if isinstance(value, dict)
            },
            "user_requirements": {
                str(key): list(values)
                for key, values in self.user_requirements.items()
            },
            "calibration_attempts": dict(self.calibration_attempts),
            "protocol_steps": self.protocol_steps,
            "ui_plan_snapshots": self.ui_plan_snapshots,
            "result_drafts": self.result_drafts,
            "retry_guards": self.retry_guards,
            "learning_event_ids": list(self.learning_event_ids),
            "photoshop_reports": self.photoshop_reports,
            "variant_manifests": self.variant_manifests,
            "checkpoint_version": int(self.checkpoint_version),
            "saved_at": self.saved_at,
            "run_state": self.run_state,
            "active_node_id": self.active_node_id,
            "active_inputs": self.active_inputs,
            "active_operation": self.active_operation,
            "event_cursor": int(self.event_cursor),
            "qa_scores": self.qa_scores,
            "retry_contracts": self.retry_contracts,
            "file_ledgers": self.file_ledgers,
            "prompt_cache_keys": dict(self.prompt_cache_keys),
            "qa_cache_keys": dict(self.qa_cache_keys),
        }

    @classmethod
    def from_event(cls, raw: dict[str, Any]) -> RunCheckpoint:
        # A local signal carries all the typed fields. Persisted and older
        # events still go through the normal migration and validation path.
        if isinstance(raw, _CheckpointSnapshot):
            return cls(**raw)
        return cls.from_dict(raw)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> RunCheckpoint:
        return cls(
            started=bool(raw.get("started", False)),
            steps=int(raw.get("steps", 0)),
            queue=[str(item) for item in raw.get("queue", [])],
            pending_inputs=dict(raw.get("pending_inputs") or {}),
            port_counts=dict(raw.get("port_counts") or {}),
            limit_grants=dict(raw.get("limit_grants") or {}),
            thread_ids=dict(raw.get("thread_ids") or {}),
            thread_inputs={
                str(key): {
                    str(mark): str(value) for mark, value in dict(marks).items()
                }
                for key, marks in dict(raw.get("thread_inputs") or {}).items()
                if isinstance(marks, dict)
            },
            iterations=dict(raw.get("iterations") or {}),
            outputs=dict(raw.get("outputs") or {}),
            history=dict(raw.get("history") or {}),
            protocol_records=dict(raw.get("protocol_records") or {}),
            protocol_path=str(raw.get("protocol_path", "")),
            task_progress=dict(raw.get("task_progress") or {}),
            task_attempts={
                str(key): int(value)
                for key, value in dict(raw.get("task_attempts") or {}).items()
            },
            task_transition_receipts={
                str(key): dict(value)
                for key, value in dict(
                    raw.get("task_transition_receipts") or {}
                ).items()
                if isinstance(value, dict)
            },
            user_requirements={
                str(key): [
                    str(item).strip()
                    for item in (value if isinstance(value, list) else [value])
                    if str(item).strip()
                ]
                for key, value in dict(
                    raw.get("user_requirements") or {}
                ).items()
            },
            calibration_attempts={
                str(key): int(value)
                for key, value in dict(
                    raw.get("calibration_attempts") or {}
                ).items()
            },
            protocol_steps=dict(raw.get("protocol_steps") or {}),
            ui_plan_snapshots={
                str(key): dict(value)
                for key, value in dict(raw.get("ui_plan_snapshots") or {}).items()
                if isinstance(value, dict)
            },
            result_drafts={
                str(key): dict(value)
                for key, value in dict(raw.get("result_drafts") or {}).items()
                if isinstance(value, dict)
            },
            retry_guards={
                str(key): dict(value)
                for key, value in dict(raw.get("retry_guards") or {}).items()
                if isinstance(value, dict)
            },
            learning_event_ids=[
                str(item) for item in raw.get("learning_event_ids", []) if str(item)
            ],
            photoshop_reports={
                str(key): dict(value)
                for key, value in dict(raw.get("photoshop_reports") or {}).items()
                if isinstance(value, dict)
            },
            variant_manifests={
                str(key): dict(value)
                for key, value in dict(raw.get("variant_manifests") or {}).items()
                if isinstance(value, dict)
            },
            checkpoint_version=max(1, int(raw.get("checkpoint_version", 1))),
            saved_at=str(raw.get("saved_at") or ""),
            run_state=str(raw.get("run_state") or "idle"),
            active_node_id=str(raw.get("active_node_id") or ""),
            active_inputs=dict(raw.get("active_inputs") or {}),
            active_operation=dict(raw.get("active_operation") or {}),
            event_cursor=max(0, int(raw.get("event_cursor", 0))),
            qa_scores={
                str(key): [dict(item) for item in value if isinstance(item, dict)]
                for key, value in dict(raw.get("qa_scores") or {}).items()
                if isinstance(value, list)
            },
            retry_contracts={
                str(key): dict(value)
                for key, value in dict(raw.get("retry_contracts") or {}).items()
                if isinstance(value, dict)
            },
            file_ledgers={
                str(key): [dict(item) for item in value if isinstance(item, dict)]
                for key, value in dict(raw.get("file_ledgers") or {}).items()
                if isinstance(value, list)
            },
            prompt_cache_keys={
                str(key): str(value)
                for key, value in dict(raw.get("prompt_cache_keys") or {}).items()
            },
            qa_cache_keys={
                str(key): str(value)
                for key, value in dict(raw.get("qa_cache_keys") or {}).items()
            },
        )

    def node_results(self) -> dict[str, NodeResult]:
        return {
            node_id: NodeResult.from_dict(raw) for node_id, raw in self.outputs.items()
        }


class WorkflowRunner:
    def __init__(
        self,
        workflow: Workflow,
        *,
        project_path: Path | None = None,
        on_event: EventCallback | None = None,
        checkpoint: RunCheckpoint | None = None,
        intervention_responses: dict[str, Any] | None = None,
        run_directory: Path | None = None,
        max_steps: int = MAX_STEPS,
    ) -> None:
        self.workflow = workflow
        # Before run(), helpers can still be used with a mutable workflow.
        self._graph: Workflow | WorkflowIndex = workflow
        self.project_path = project_path
        self.on_event = on_event
        self.checkpoint = checkpoint or RunCheckpoint()
        self.intervention_responses = dict(intervention_responses or {})
        self.run_directory = run_directory
        self.max_steps = max_steps
        self.protocol: WorkReviewProtocol | None = None
        self.outputs: dict[str, NodeResult] = self.checkpoint.node_results()
        self._stop = threading.Event()
        # A graceful stop lets the active operation finish and prevents
        # the next node from starting.
        self._graceful = threading.Event()
        self._topo_index: dict[str, int] = {}
        self._last_steps: list[dict[str, Any]] = []
        self._last_resumed = False
        self._last_prompt = ""
        self._last_instructions = ""
        self._last_attachments: list[str] = []
        self._resume_event = threading.Event()
        self._resume_event.set()
        self._control_lock = threading.RLock()
        self._pause_generation = 0
        self._active_codex: CodexAdapter | None = None
        self._reference_analysis_receipts: dict[str, dict[str, Any]] = {}
        self._recover_task_transition_receipts()

    def _event_snapshot(self) -> dict[str, Any]:
        # to_dict already copies the queue, flat maps, thread inputs and
        # user requirements. Only the nested, mutable fields need a walk.
        snapshot = _CheckpointSnapshot(self.checkpoint.to_dict())
        memo: dict[int, Any] = {}
        for name in (
            "pending_inputs",
            "protocol_records",
            "task_progress",
            "task_transition_receipts",
            "protocol_steps",
            "ui_plan_snapshots",
            "result_drafts",
            "retry_guards",
            "photoshop_reports",
            "variant_manifests",
            "active_inputs",
            "active_operation",
            "qa_scores",
            "retry_contracts",
            "file_ledgers",
        ):
            value = snapshot[name]
            snapshot[name] = _copy_event_data(value, memo) if value else {}
        # _store detaches each record once. The growing maps and history
        # lists still need their own containers for queued signals.
        snapshot["outputs"] = self.checkpoint.outputs.copy()
        snapshot["history"] = {
            key: items.copy() for key, items in self.checkpoint.history.items()
        }
        return snapshot

    def _checkpoint_boundary(self, state: str, *, emit: bool = True) -> None:
        self.checkpoint.run_state = state
        self.checkpoint.saved_at = datetime.now(timezone.utc).isoformat()
        if emit:
            self._emit(
                "checkpoint_updated",
                message="Flow state saved",
                checkpoint_state=state,
                active_node_id=self.checkpoint.active_node_id,
                saved_at=self.checkpoint.saved_at,
                # A queued Qt signal must never observe later scheduler changes.
                checkpoint=self._event_snapshot() if self.on_event is not None else None,
            )

    def _restore_interrupted_active_node(self) -> None:
        node_id = str(self.checkpoint.active_node_id or "")
        if not node_id or self._graph.find(node_id) is None:
            return
        if node_id not in self.checkpoint.pending_inputs:
            self.checkpoint.pending_inputs[node_id] = dict(
                self.checkpoint.active_inputs or {}
            )
        if node_id not in self.checkpoint.queue:
            self.checkpoint.queue.insert(0, node_id)
        self.checkpoint.active_node_id = ""
        self.checkpoint.active_inputs = {}
        self.checkpoint.active_operation = {}

    def _requeue_active_node(self, node_id: str, inputs: dict[str, Any]) -> None:
        self.checkpoint.pending_inputs[node_id] = dict(inputs)
        if node_id not in self.checkpoint.queue:
            self.checkpoint.queue.insert(0, node_id)
        self.checkpoint.active_node_id = ""
        self.checkpoint.active_inputs = {}
        self.checkpoint.active_operation = {}
        self.checkpoint.steps = max(0, self.checkpoint.steps - 1)

    def cancel(self) -> None:
        if self._stop.is_set():
            return
        self._stop.set()
        self._resume_event.set()
        with self._control_lock:
            codex = self._active_codex
        if codex is not None:
            threading.Thread(
                target=codex.cancel_active,
                name="FlowAI-Codex-Interrupt",
                daemon=True,
            ).start()
        self._emit("run_cancel_requested", message="Stop requested")

    def request_stop(
        self, reason: str = "Flow is stopping the current operation and will save progress"
    ) -> None:
        """Interrupt the current turn, requeue its node and keep a resumable state."""
        if self._stop.is_set() or self._graceful.is_set():
            return
        self._graceful.set()
        # A paused runner is waiting at the barrier. Release it here
        # so pressing Stop while paused takes effect immediately,
        # without requiring the user to click Resume first.
        self._resume_event.set()
        with self._control_lock:
            codex = self._active_codex
        if codex is not None:
            threading.Thread(
                target=codex.cancel_active,
                name="FlowAI-Codex-Resumable-Stop",
                daemon=True,
            ).start()
        self._emit("run_stop_requested", message=reason)

    def pause(self, reason: str = "Run paused") -> None:
        """Pause between nodes while allowing the current agent turn to finish."""
        if self._stop.is_set() or not self._resume_event.is_set():
            return
        # Pausing after Stop would restore the barrier that Stop just released.
        if self._graceful.is_set():
            return
        with self._control_lock:
            self._pause_generation += 1
            self._resume_event.clear()
        self._emit("run_paused", message=reason)

    def resume(self, reason: str = "Run resumed") -> None:
        if self._stop.is_set() or self._resume_event.is_set():
            return
        self._resume_event.set()
        self._emit("run_resumed", message=reason)

    def update_node_config(self, node_id: str, updates: dict[str, Any]) -> bool:
        """Apply explicitly safe live settings to the runner snapshot."""
        allowed = {
            "true_limit",
            "false_limit",
            "task_attempt_limit",
            "wait_for_confirmation",
        }
        clean: dict[str, Any] = {}
        for key, value in updates.items():
            if key not in allowed:
                continue
            if key in {"true_limit", "false_limit", "task_attempt_limit"}:
                try:
                    clean[key] = max(1, int(value))
                except (TypeError, ValueError):
                    continue
            else:
                clean[key] = bool(value)
        node = self._graph.find(node_id)
        if node is None or node.kind != "result" or not clean:
            return False
        with self._control_lock:
            node.config.update(clean)
        self._emit(
            "node_config_updated",
            node=node,
            message="Result settings updated during the run",
            updates=clean,
        )
        return True

    def _wait_until_resumed(self) -> None:
        while not self._resume_event.wait(0.25):
            if self._stop.is_set():
                raise RunCancelled("Flow stopped")
        if self._stop.is_set():
            raise RunCancelled("Flow stopped")

    def _stage(self, node: FlowNode, current: int, name: str) -> None:
        self._emit(
            "node_stage",
            node=node,
            message=name,
            stage=current,
            stage_total=6,
            stage_name=name,
        )

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------

    def _reachable_from(self, sources: list[str]) -> set[str]:
        """All nodes reachable from the given nodes by any path.

        The initial queue only needs to know whether data can arrive.
        The branch it takes is irrelevant here.
        """
        seen: set[str] = set()
        stack = list(sources)
        while stack:
            for edge in self._graph.outgoing(stack.pop()):
                if edge.target not in seen:
                    seen.add(edge.target)
                    stack.append(edge.target)
        return seen

    def _initial_queue(self) -> list[str]:
        """Return starting nodes, explicitly excluding Calibration Stop.

        A node fed only by Result can also start a loop-based
        Flow. If the node is reachable from a real
        entry point, it belongs in the middle of the chain and must wait
        for its inputs before running.
        """
        routed = [
            node
            for node in self.workflow.routed_nodes()
            if node.kind not in NEVER_SEEDED
        ]
        downstream = self._reachable_from(
            [node.id for node in routed if not self._graph.incoming(node.id)]
        )
        return [
            node.id
            for node in routed
            if node.id not in downstream
            and not (
                node.kind == "tasks_manager"
                and str(node.config.get("task_source") or "static") == "input_once"
                and node.id not in self.checkpoint.ui_plan_snapshots
            )
            and not any(
                (source := self._graph.find(edge.source)) is not None
                and source.kind != "result"
                for edge in self._graph.incoming(node.id)
            )
        ]

    def run(self) -> RunCheckpoint:
        # Topology is fixed during a run. Rebuild on every start or resume
        # so edits made between runs never leave stale edges in the queue.
        errors, graph = self.workflow.validate_and_index()
        if errors:
            raise WorkflowError("\n".join(errors))
        self._graph = graph
        workspace = self.workflow.resolved_workspace(self.project_path)
        if not workspace.is_dir():
            raise WorkflowError(f"Workspace does not exist: {workspace}")

        self._restore_interrupted_active_node()
        self._checkpoint_boundary("running", emit=False)
        self._emit("run_started", message=f"Starting Flow “{self.workflow.name}”")
        self._topo_index = graph.topo_index

        reviewer = next(iter(self._graph.nodes_of_kind("work_reviewer")), None)
        if not self.checkpoint.started:
            self.checkpoint.queue = self._initial_queue()
            self.checkpoint.started = True
        if reviewer is not None:
            self._start_protocol(reviewer)

        needs_codex = any(node.kind in AGENT_KINDS for node in self.workflow.nodes)
        codex_context = CodexAdapter() if needs_codex else nullcontext(None)

        status = "success"
        paused = False
        failure = ""
        with codex_context as codex:
            with self._control_lock:
                self._active_codex = codex
            while self.checkpoint.queue:
                try:
                    self._wait_until_resumed()
                except RunCancelled:
                    self._checkpoint_boundary("stopped_resumable")
                    self._emit("run_stopped", message="Flow stopped and saved")
                    status = "stopped"
                    break

                # At this point the previous node has already finished and
                # dispatched its results. The checkpoint is ready to resume.
                # Leave the next node in the queue.
                if self._graceful.is_set():
                    status = "stopped"
                    self._checkpoint_boundary("stopped_resumable")
                    self._emit(
                        "run_stopped",
                        message="Flow stopped. Progress saved. You can resume later.",
                    )
                    break

                node_id = self._take_next()
                node = graph.nodes[node_id]
                self.checkpoint.steps += 1
                if self.checkpoint.steps > self.max_steps:
                    raise WorkflowError(
                        f"Step limit exceeded ({self.max_steps}). "
                        "The Flow may be stuck in a loop. Check the limits on the Result node."
                    )

                inputs = self.checkpoint.pending_inputs.pop(node_id, {})
                self.checkpoint.active_node_id = node_id
                self.checkpoint.active_inputs = dict(inputs)
                self.checkpoint.active_operation = {
                    "node_id": node_id,
                    "node_title": node.title,
                    "task_id": self._active_task_id_for(node),
                    "started_at": datetime.now(timezone.utc).isoformat(),
                }
                self._checkpoint_boundary("running")
                iteration = self.checkpoint.iterations.get(node_id, 0) + 1
                self._emit(
                    "node_started", node=node, inputs=inputs, iteration=iteration
                )
                self._stage(node, 1, "Preparing inputs")
                started = time.perf_counter()
                started_at = datetime.now(timezone.utc).isoformat()
                self._last_steps = []
                self._last_resumed = False

                try:
                    result = self._execute_with_retries(
                        node=node, inputs=inputs, workspace=workspace, codex=codex
                    )
                except RunStopped:
                    self._requeue_active_node(node_id, inputs)
                    self._checkpoint_boundary("stopped_resumable")
                    self._emit(
                        "run_stopped",
                        node=node,
                        message="Flow stopped. The active node is back in the queue.",
                    )
                    status = "stopped"
                    break
                except RunCancelled:
                    self._requeue_active_node(node_id, inputs)
                    self._checkpoint_boundary("stopped_resumable")
                    cancelled_turn = NodeResult(
                        node.id,
                        "cancelled",
                        text=(
                            "The active turn was interrupted. The node is back in the queue "
                            "for the next resume"
                        ),
                    )
                    self._emit(
                        "node_cancelled", node=node, result=cancelled_turn
                    )
                    self._emit(
                        "run_stopped",
                        node=node,
                        message=(
                            "Flow stopped immediately. The active node is back "
                            "in the queue and progress has been saved"
                        ),
                    )
                    status = "stopped"
                    break
                except InterventionRequired as exc:
                    # The node must run again after the reply. Restore its inputs
                    # and its position in the queue.
                    self.checkpoint.pending_inputs[node_id] = inputs
                    self.checkpoint.queue.insert(0, node_id)
                    self.checkpoint.steps -= 1
                    self.checkpoint.active_node_id = ""
                    self.checkpoint.active_inputs = {}
                    self.checkpoint.active_operation = {}
                    self._checkpoint_boundary("attention")
                    result = NodeResult(
                        node_id=node.id,
                        status="waiting",
                        text=str(exc),
                        data={"request": exc.request},
                        started_at=started_at,
                        finished_at=datetime.now(timezone.utc).isoformat(),
                        duration_seconds=round(time.perf_counter() - started, 3),
                    )
                    self._store(node, result, iteration=iteration, count=False)
                    self._emit("node_waiting", node=node, result=result)
                    self._emit(
                        "intervention_required",
                        node=node,
                        message=str(exc),
                        request=exc.request,
                    )
                    paused = True
                    break
                except Exception as exc:
                    LOGGER.exception(
                        "Node failed: workflow=%r node=%r id=%s iteration=%s",
                        self.workflow.name,
                        node.title,
                        node.id,
                        iteration,
                    )
                    result = NodeResult(
                        node_id=node.id,
                        status="failed",
                        error=str(exc),
                        started_at=started_at,
                        finished_at=datetime.now(timezone.utc).isoformat(),
                        duration_seconds=round(time.perf_counter() - started, 3),
                    )
                    self._store(node, result, iteration=iteration)
                    self._record_protocol(node, result, iteration)
                    self._emit("node_failed", node=node, result=result)
                    self._emit(
                        "run_failed", message=f"Node error “{node.title}”: {exc}"
                    )
                    self.checkpoint.active_node_id = ""
                    self.checkpoint.active_inputs = {}
                    self.checkpoint.active_operation = {}
                    self._checkpoint_boundary("failed")
                    status = "failed"
                    failure = str(exc)
                    break

                self._stage(node, 6, "Saving and forwarding the result")
                try:
                    self._wait_until_resumed()
                except RunCancelled:
                    self._requeue_active_node(node_id, inputs)
                    self._checkpoint_boundary("stopped_resumable")
                    self._emit(
                        "run_stopped",
                        node=node,
                        message=(
                            "Flow stopped before forwarding the result. The node "
                            "is back in the queue"
                        ),
                    )
                    status = "stopped"
                    break
                result.started_at = started_at
                result.finished_at = datetime.now(timezone.utc).isoformat()
                result.duration_seconds = round(time.perf_counter() - started, 3)
                if node.kind == "result":
                    self._commit_task_transition_receipt(node, result)
                self._store(node, result, iteration=iteration)
                self._record_protocol(node, result, iteration)
                self._emit(
                    "node_finished",
                    node=node,
                    result=result,
                    iteration=iteration,
                    port_counts=dict(self.checkpoint.port_counts),
                )
                self._dispatch(node, result)
                self.checkpoint.active_node_id = ""
                self.checkpoint.active_inputs = {}
                self.checkpoint.active_operation = {}
                self._checkpoint_boundary("running")

            if self._stop.is_set() and status not in {"cancelled", "stopped"}:
                status = "stopped"
                self._checkpoint_boundary("stopped_resumable")
                self._emit("run_stopped", message="Flow stopped and saved")
            # Skip the summary for a stopped run. The Work Reviewer
            # would otherwise draw conclusions about unfinished work.
            if not paused and status not in {"cancelled", "stopped"}:
                if self.protocol is not None:
                    self.protocol.finish(status, self._failed_task_titles())
                if reviewer is not None and codex is not None:
                    try:
                        self._run_work_reviewer(reviewer, workspace, codex, status)
                    except RunCancelled:
                        status = "cancelled"
                        cancelled = NodeResult(
                            reviewer.id,
                            "cancelled",
                            text="The user stopped Work Reviewer",
                        )
                        self._emit("node_cancelled", node=reviewer, result=cancelled)
                        self._emit("run_cancelled", message="Flow stopped")
            with self._control_lock:
                self._active_codex = None

        if not paused and status == "success":
            self._checkpoint_boundary("finished")
            self._emit("run_finished", message="Flow completed successfully")
        elif failure:
            pass
        return self.checkpoint

    def _take_next(self) -> str:
        """Take the node with the lowest topological index.

        At a join, a node waiting for input from multiple branches
        must run after all its predecessors.
        """
        queue = self.checkpoint.queue
        if len(queue) == 1:
            return queue.pop()
        try:
            node_id = min(queue, key=self._topo_index.__getitem__)
        except KeyError:
            # Preserve the previous ordering for unknown IDs in a legacy run.
            limit = len(self._topo_index)
            node_id = min(queue, key=lambda item: self._topo_index.get(item, limit))
        queue.remove(node_id)
        return node_id

    def _store(
        self, node: FlowNode, result: NodeResult, *, iteration: int, count: bool = True
    ) -> None:
        self.outputs[node.id] = result
        record = result.to_dict()
        record["data"] = _copy_event_data(result.data)
        self.checkpoint.outputs[node.id] = record
        self.checkpoint.history.setdefault(node.id, []).append(record)
        if count:
            self.checkpoint.iterations[node.id] = iteration

    def _dispatch(self, node: FlowNode, result: NodeResult) -> None:
        port = DEFAULT_PORT
        note = ""
        if node.kind in {"result", "tasks_manager"} and isinstance(result.data, dict):
            port = str(result.data.get("branch") or DEFAULT_PORT)
            note = str(result.data.get("user_note") or "")

        source = result.to_dict()
        all_outputs = None
        for edge in self._graph.outgoing(node.id, port):
            value = resolve_path(source, edge.source_path, default=None)
            if all_outputs is None and (edge.condition.strip() or edge.transform.strip()):
                all_outputs = {key: item.to_dict() for key, item in self.outputs.items()}
            context = {"source": source, "value": value, "outputs": all_outputs}
            if edge.condition.strip() and not bool(safe_eval(edge.condition, context)):
                continue
            bucket = self.checkpoint.pending_inputs.setdefault(edge.target, {})
            if edge.transform.strip():
                value = render_template(edge.transform, {**context, "inputs": bucket})
            self._assign_input(bucket, edge.target_variable, value)
            if note:
                bucket["user_note"] = note
            if edge.target not in self.checkpoint.queue:
                self.checkpoint.queue.append(edge.target)

    @staticmethod
    def _assign_input(inputs: dict[str, Any], name: str, value: Any) -> None:
        key = name.strip()
        if key not in inputs:
            inputs[key] = value
        elif isinstance(inputs[key], list):
            # The first list can still belong to a source node or an earlier event.
            inputs[key] = [*inputs[key], value]
        else:
            inputs[key] = [inputs[key], value]

    @staticmethod
    def _existing_input_files(value: Any, workspace: Path) -> list[str]:
        found: list[str] = []
        found_keys: set[str] = set()
        visited_containers: set[int] = set()

        def visit(item: Any) -> None:
            if isinstance(item, dict):
                identity = id(item)
                if identity in visited_containers:
                    return
                visited_containers.add(identity)
                for nested in item.values():
                    visit(nested)
                return
            if isinstance(item, (list, tuple, set)):
                identity = id(item)
                if identity in visited_containers:
                    return
                visited_containers.add(identity)
                for nested in item:
                    visit(nested)
                return
            if not isinstance(item, str):
                return
            raw_path = item.strip()
            if (
                not raw_path
                or len(raw_path) > 2048
                or any(character in raw_path for character in ("\x00", "\r", "\n"))
            ):
                return
            candidate = Path(raw_path).expanduser()
            if not candidate.is_absolute():
                candidate = workspace / candidate
            try:
                candidate = candidate.absolute()
                exists = candidate.is_file()
            except (OSError, RuntimeError):
                return
            path = str(candidate)
            key = path.casefold()
            if exists and key not in found_keys:
                found_keys.add(key)
                found.append(path)

        visit(value)
        return found

    def _execute_with_retries(
        self,
        *,
        node: FlowNode,
        inputs: dict[str, Any],
        workspace: Path,
        codex: CodexAdapter | None,
    ) -> NodeResult:
        retries = max(0, int(node.config.get("retries", 0)))
        attempt = 0
        transport_recoveries = 0
        turn_recoveries = 0
        while attempt <= retries:
            self._wait_until_resumed()
            with self._control_lock:
                pause_generation = self._pause_generation
            try:
                return self._execute_node(node, inputs, workspace, codex)
            except InterventionRequired:
                raise
            except RunStopped:
                raise
            except RunCancelled:
                raise
            except TurnInterrupted as exc:
                if self._stop.is_set():
                    raise RunCancelled("Flow stopped")
                if self._graceful.is_set():
                    raise RunStopped("Flow stopped with progress saved") from exc
                if exc.reset_thread:
                    # A crashed app-server cannot safely continue an in-flight turn.
                    # One fresh-thread recovery is automatic even when node retries=0.
                    if transport_recoveries >= 1:
                        raise
                    transport_recoveries += 1
                    scope = self._thread_scope(node, self._active_task_id_for(node))
                    old_id = self.checkpoint.thread_ids.pop(scope, None)
                    if old_id and old_id not in self.checkpoint.thread_ids.values():
                        self.checkpoint.thread_inputs.pop(old_id, None)
                else:
                    # A repeated interrupted turn must not loop outside max_steps.
                    if turn_recoveries >= max(1, retries):
                        raise
                    turn_recoveries += 1
                self._wait_until_resumed()
                self._emit(
                    "node_retry",
                    node=node,
                    message=(
                        "Codex restarted. Retrying the turn in a new thread."
                        if exc.reset_thread
                        else "Agent turn interrupted. Retrying in the same thread."
                    ),
                )
                continue
            except Exception as exc:
                if self._stop.is_set():
                    raise RunCancelled("Flow stopped") from exc
                if self._graceful.is_set():
                    raise RunStopped("Flow stopped with progress saved") from exc
                with self._control_lock:
                    interrupted_by_system = pause_generation != self._pause_generation
                if interrupted_by_system:
                    self._wait_until_resumed()
                    self._emit(
                        "node_retry",
                        node=node,
                        message="Connection restored after the computer woke up or was unlocked",
                    )
                    continue
                if attempt >= retries:
                    raise
                attempt += 1
                self._emit(
                    "node_retry",
                    node=node,
                    message=f"Attempt {attempt + 1} of {retries + 1}",
                )
        raise AssertionError("unreachable")

    # ------------------------------------------------------------------
    # Node executors
    # ------------------------------------------------------------------

    def _execute_node(
        self,
        node: FlowNode,
        inputs: dict[str, Any],
        workspace: Path,
        codex: CodexAdapter | None,
    ) -> NodeResult:
        if node.kind in AGENT_KINDS and node.kind != "calibrator":
            response = self.intervention_responses.pop(node.id, None)
            if isinstance(response, dict) and response.get("action") == "retry_task":
                note = str(response.get("note") or "").strip()
                if note:
                    inputs = dict(inputs)
                    inputs["user_note"] = note
        context = {
            "inputs": inputs,
            **inputs,
            "workflow": {"name": self.workflow.name},
            "grill_summary": self.workflow.grill_summary
            or "No specific agreements were made.",
            "node_iteration": self.checkpoint.iterations.get(node.id, 0) + 1,
        }

        if node.kind == "entry":
            self._stage(node, 4, "Processing initial data")
            configured = node.config.get("json")
            data = dict(configured) if isinstance(configured, dict) else {}
            text = str(node.config.get("text", ""))
            data.setdefault("text", text)
            data.setdefault("task", text)
            data["attachments"] = [
                str(item) for item in node.config.get("attachments", []) if str(item)
            ]
            return NodeResult(node.id, "success", text=text, data=data)

        if node.kind == "tasks_manager":
            self._stage(node, 4, "Selecting the next task")
            return self._execute_tasks_manager(node, inputs, workspace)

        if node.kind == "result":
            self._stage(node, 4, "Evaluating the branch condition")
            return self._execute_result(node, inputs, context, workspace)

        if node.kind == "calibrator":
            return self._execute_calibrator(node, inputs, context, workspace, codex)

        if node.kind in AGENT_KINDS:
            return self._execute_agent(node, inputs, context, workspace, codex)

        raise WorkflowError(f"Unsupported node type: {node.kind}")

    def _managed_tasks_for_node(self, node: FlowNode) -> list[dict[str, Any]]:
        snapshot = self.checkpoint.ui_plan_snapshots.get(node.id)
        if isinstance(snapshot, dict) and isinstance(snapshot.get("tasks"), list):
            return normalize_managed_tasks(snapshot["tasks"])
        return normalize_managed_tasks(node.config.get("tasks"))

    def _freeze_ui_plan(
        self,
        node: FlowNode,
        inputs: dict[str, Any],
        workspace: Path,
    ) -> dict[str, Any]:
        existing = self.checkpoint.ui_plan_snapshots.get(node.id)
        if isinstance(existing, dict) and isinstance(existing.get("tasks"), list):
            return existing

        plan = find_ui_plan(inputs)
        tasks = normalize_ui_tasks(plan.get("tasks") if plan else None)
        if not tasks:
            raise WorkflowError(
                f"Node “{node.title}” uses input_once but received no "
                "ui_project_spec.tasks with nonempty prompt fields."
            )
        frozen_plan = dict(plan)
        frozen_plan["tasks"] = tasks
        snapshot = {
            "approved_at": datetime.now(timezone.utc).isoformat(),
            "plan_hash": payload_sha256(frozen_plan),
            "plan": frozen_plan,
            "tasks": tasks,
        }
        self.checkpoint.ui_plan_snapshots[node.id] = snapshot

        save_path = str(
            node.config.get("plan_save_path") or "ui_project_spec.json"
        ).strip()
        target = workspace_child(workspace, save_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(frozen_plan, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self._emit(
            "ui_plan_frozen",
            node=node,
            message=f"Approved UI plan saved to {target}",
            plan_hash=snapshot["plan_hash"],
            task_count=len(tasks),
            plan_path=str(target),
        )
        return snapshot

    def _execute_tasks_manager(
        self,
        node: FlowNode,
        inputs: dict[str, Any] | None = None,
        workspace: Path | None = None,
    ) -> NodeResult:
        inputs = inputs or {}
        workspace = workspace or self.workflow.resolved_workspace(self.project_path)
        task_source = str(node.config.get("task_source") or "static").strip()
        snapshot: dict[str, Any] = {}
        if task_source == "input_once":
            snapshot = self._freeze_ui_plan(node, inputs, workspace)
            tasks = normalize_managed_tasks(snapshot.get("tasks"))
        else:
            tasks = normalize_managed_tasks(node.config.get("tasks"))
        valid_ids = {str(task["id"]) for task in tasks}
        progress = self.checkpoint.task_progress.setdefault(
            node.id,
            {
                "active_task_id": "",
                "completed_task_ids": [],
                "failed_task_ids": [],
            },
        )
        times: dict[str, dict[str, float]] = progress.setdefault("times", {})
        now = time.time()

        def _close_task(task_id: str) -> None:
            record = times.get(task_id)
            if not record or record.get("finished"):
                return
            record["finished"] = now
            record["seconds"] = max(
                0.0, now - float(record.get("started", now))
            )

        failed = [
            str(task_id)
            for task_id in progress.get("failed_task_ids", [])
            if str(task_id) in valid_ids
        ]
        completed = [
            str(task_id)
            for task_id in progress.get("completed_task_ids", [])
            if str(task_id) in valid_ids and str(task_id) not in failed
        ]
        active_id = str(progress.get("active_task_id", ""))
        if active_id in failed:
            _close_task(active_id)
        elif active_id in valid_ids and active_id not in completed:
            completed.append(active_id)
            _close_task(active_id)

        finished = set(completed) | set(failed)
        active_task: dict[str, Any] | None = next(
            (task for task in tasks if str(task["id"]) not in finished),
            None,
        )
        active_id = str(active_task["id"]) if active_task is not None else ""
        if active_id and active_id not in times:
            times[active_id] = {"started": now, "finished": 0.0, "seconds": 0.0}
        progress["active_task_id"] = active_id
        progress["completed_task_ids"] = completed
        progress["failed_task_ids"] = failed

        states = []
        for index, task in enumerate(tasks):
            task_id = str(task["id"])
            status = (
                "failed"
                if task_id in failed
                else "completed"
                if task_id in completed
                else "running"
                if task_id == active_id
                else "pending"
            )
            record = times.get(task_id, {})
            if status == "running" and record:
                seconds = max(0.0, now - float(record.get("started", now)))
            else:
                seconds = float(record.get("seconds", 0.0))
            states.append(
                {
                    "id": task_id,
                    "title": managed_task_title(task, index),
                    "status": status,
                    "seconds": round(seconds, 3),
                }
            )

        total_seconds = round(sum(item["seconds"] for item in states), 3)
        branch = "next" if active_task is not None else "done"
        message = (
            f"Activated: {managed_task_title(active_task, tasks.index(active_task))}"
            if active_task is not None
            else "All tasks completed"
        )
        self._emit(
            "tasks_progress",
            node=node,
            message=message,
            task_states=states,
            active_task_id=active_id,
            completed_count=len(completed),
            failed_count=len(failed),
            task_count=len(tasks),
            total_seconds=total_seconds,
        )

        if active_task is None:
            data = {
                "branch": branch,
                "tasks": states,
                "completed_count": len(completed),
                "failed_count": len(failed),
                "task_count": len(tasks),
                "total_seconds": total_seconds,
            }
            if snapshot:
                data["ui_plan_hash"] = str(snapshot.get("plan_hash") or "")
                data["ui_project_spec"] = dict(snapshot.get("plan") or {})
            return NodeResult(node.id, "success", text=message, data=data)

        task_index = tasks.index(active_task)
        prompt = str(active_task.get("prompt", ""))
        attachments = [
            str(path) for path in active_task.get("attachments", []) if str(path)
        ]
        task_payload = {
            "id": active_id,
            "index": task_index,
            "number": task_index + 1,
            "title": managed_task_title(active_task, task_index),
            "prompt": prompt,
            "screen": str(active_task.get("screen") or ""),
            "states": [
                str(item) for item in active_task.get("states", []) if str(item)
            ],
            "acceptance_criteria": [
                str(item)
                for item in active_task.get("acceptance_criteria", [])
                if str(item)
            ],
            "export_profile": str(
                active_task.get("export_profile") or "baseline"
            ),
            "attachments": attachments,
        }
        previous_transition = self._previous_task_transition(node, active_id)
        data = {
            "branch": branch,
            "prompt": prompt,
            "task": task_payload,
            "attachments": attachments,
            "tasks": states,
            "completed_count": len(completed),
            "failed_count": len(failed),
            "task_count": len(tasks),
            "total_seconds": total_seconds,
        }
        if snapshot:
            data["ui_plan_hash"] = str(snapshot.get("plan_hash") or "")
            data["ui_project_spec"] = dict(snapshot.get("plan") or {})
        if previous_transition:
            data["previous_task_transition"] = previous_transition
        return NodeResult(node.id, "success", text=prompt, data=data)

    @staticmethod
    def _transition_receipt_key(manager_id: str, task_id: str) -> str:
        return f"{manager_id}:{task_id}"

    def _tasks_manager_for_result(self, result_id: str) -> FlowNode | None:
        """Return the manager whose task is finalized by this Result node."""
        candidates: list[FlowNode] = []
        for port in ("true", "exhausted"):
            for edge in self._graph.outgoing(result_id, port):
                target = self._graph.find(edge.target)
                if target is not None and target.kind == "tasks_manager":
                    candidates.append(target)
        if candidates:
            return next(
                (
                    item
                    for item in candidates
                    if str(
                        self.checkpoint.task_progress.get(item.id, {}).get(
                            "active_task_id", ""
                        )
                    )
                ),
                candidates[0],
            )
        return next(
            (
                item
                for item in self._graph.nodes_of_kind("tasks_manager")
                if self._is_forward_upstream(item.id, result_id)
            ),
            None,
        )

    def _record_task_transition_receipt(
        self,
        *,
        manager: FlowNode,
        task_id: str,
        result: FlowNode,
        candidate_path: str,
        confirmed_by_user: bool,
        confirmed_at: str | None = None,
        recovered: bool = False,
    ) -> dict[str, Any]:
        key = self._transition_receipt_key(manager.id, task_id)
        existing = self.checkpoint.task_transition_receipts.get(key)
        if isinstance(existing, dict) and existing.get("status") == "approved":
            return dict(existing)
        receipt: dict[str, Any] = {
            "status": "approved",
            "manager_id": manager.id,
            "task_id": task_id,
            "result_node_id": result.id,
            "branch": "true",
            "verdict": True,
            "confirmed_by_user": bool(confirmed_by_user),
            "confirmed_at": confirmed_at or datetime.now().astimezone().isoformat(),
            "candidate_path": candidate_path,
        }
        if recovered:
            receipt["recovered_from_history"] = True
        self.checkpoint.task_transition_receipts[key] = receipt
        self._emit(
            "task_transition_recovered" if recovered else "task_transition_recorded",
            node=result,
            message=(
                "Restored the confirmed transition between tasks"
                if recovered
                else "Saved the confirmed transition between tasks"
            ),
            receipt=dict(receipt),
        )
        return dict(receipt)

    def _commit_task_transition_receipt(
        self, result_node: FlowNode, result: NodeResult
    ) -> None:
        raw = result.data.get("task_transition_receipt")
        if not isinstance(raw, dict):
            return
        receipt = dict(raw)
        manager_id = str(receipt.get("manager_id") or "")
        task_id = str(receipt.get("task_id") or "")
        if (
            not manager_id
            or not task_id
            or receipt.get("status") != "approved"
            or receipt.get("branch") != "true"
            or receipt.get("verdict") is not True
        ):
            return
        manager = self._graph.find(manager_id)
        if manager is None or manager.kind != "tasks_manager":
            raise WorkflowError("The task transition receipt references a missing manager")

        tasks = self._managed_tasks_for_node(manager)
        task_index = next(
            (index for index, item in enumerate(tasks) if str(item["id"]) == task_id),
            -1,
        )
        next_task_id = (
            str(tasks[task_index + 1]["id"])
            if 0 <= task_index < len(tasks) - 1
            else ""
        )
        receipt.update(
            {
                "receipt_id": str(receipt.get("receipt_id") or ""),
                "flow_name": self.workflow.name,
                "project_path": str(self.project_path.resolve())
                if self.project_path
                else "",
                "next_task_id": next_task_id,
                "approved_artifact_hash": str(
                    receipt.get("approved_artifact_hash")
                    or result.data.get("approved_artifact_hash")
                    or ""
                ),
            }
        )
        receipt["receipt_id"] = receipt["receipt_id"] or quality_payload_hash(
            {
                key: receipt.get(key)
                for key in (
                    "manager_id",
                    "task_id",
                    "result_node_id",
                    "confirmed_at",
                    "approved_artifact_hash",
                )
            }
        )[:24]

        workspace = self.workflow.resolved_workspace(self.project_path)
        state_patch = self._apply_task_transition_adapter(
            result_node,
            manager,
            task_id,
            receipt,
            workspace,
        )
        receipt["state_patch"] = state_patch
        receipt["state_patch_hash"] = quality_payload_hash(state_patch)
        receipt_path = atomic_write_json(
            workspace
            / ".flowai"
            / "runtime"
            / "receipts"
            / f"{receipt['receipt_id']}.json",
            receipt,
        )
        receipt["receipt_path"] = str(receipt_path)

        progress = self.checkpoint.task_progress.setdefault(
            manager.id,
            {
                "active_task_id": task_id,
                "completed_task_ids": [],
                "failed_task_ids": [],
            },
        )
        completed = progress.setdefault("completed_task_ids", [])
        failed = progress.setdefault("failed_task_ids", [])
        if task_id not in completed:
            completed.append(task_id)
        if task_id in failed:
            failed.remove(task_id)

        key = self._transition_receipt_key(manager_id, task_id)
        self.checkpoint.task_transition_receipts[key] = receipt
        self._emit(
            "task_transition_recorded",
            node=result_node,
            message="Saved the confirmed task transition atomically",
            receipt=dict(receipt),
        )

    @staticmethod
    def _deep_merge_json(target: dict[str, Any], patch: dict[str, Any]) -> None:
        for key, value in patch.items():
            if isinstance(value, dict) and isinstance(target.get(key), dict):
                WorkflowRunner._deep_merge_json(target[key], value)
            else:
                target[key] = value

    def _apply_task_transition_adapter(
        self,
        result_node: FlowNode,
        manager: FlowNode,
        task_id: str,
        receipt: dict[str, Any],
        workspace: Path,
    ) -> dict[str, Any]:
        task = next(
            (
                item
                for item in self._managed_tasks_for_node(manager)
                if str(item["id"]) == task_id
            ),
            {},
        )
        tasks = self._managed_tasks_for_node(manager)
        task_index = next(
            (index for index, item in enumerate(tasks) if str(item["id"]) == task_id),
            -1,
        )
        task_adapter = task.get("transition_adapter") if isinstance(task, dict) else None
        configured = result_node.config.get("transition_adapter")
        adapter = (
            dict(task_adapter)
            if isinstance(task_adapter, dict)
            else dict(configured)
            if isinstance(configured, dict)
            else {}
        )
        if not adapter:
            return {"type": "checkpoint_only", "task_id": task_id}
        adapter_type = str(adapter.get("type") or "json_merge")
        if adapter_type != "json_merge":
            raise WorkflowError(f"Unknown transition adapter: {adapter_type}")
        raw_path = str(adapter.get("path") or "").strip()
        if not raw_path:
            raise WorkflowError("The json_merge transition adapter requires a path")
        path = workspace_child(workspace, raw_path)
        try:
            current = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise WorkflowError(f"Could not read transition state {path}: {exc}") from exc
        if not isinstance(current, dict):
            raise WorkflowError(f"Transition state must be a JSON object: {path}")

        task_patches = adapter.get("task_patches")
        selected_patch = (
            task_patches.get(task_id)
            if isinstance(task_patches, dict)
            else None
        )
        if not isinstance(selected_patch, dict):
            selected_patch = adapter.get("default_merge") or adapter.get("merge")
        merge = dict(selected_patch) if isinstance(selected_patch, dict) else {}
        replacements = {
            "{task_id}": task_id,
            "{receipt_id}": str(receipt.get("receipt_id") or ""),
            "{approved_artifact_hash}": str(
                receipt.get("approved_artifact_hash") or ""
            ),
        }
        typed_replacements: dict[str, Any] = {
            "{task_index}": task_index,
            "{task_number}": task_index + 1,
            "{completed_position}": max(0, task_index - 1),
            "{next_position}": max(0, task_index),
            "{next_task_number}": task_index + 2,
        }

        def render(value: Any) -> Any:
            if isinstance(value, str):
                if value in typed_replacements:
                    return typed_replacements[value]
                if value.startswith("{state.") and value.endswith("}"):
                    field = value[len("{state.") : -1]
                    if field not in current:
                        raise WorkflowError(
                            f"Transition state {path} is missing field {field}"
                        )
                    return current[field]
                if value.startswith("{receipt.") and value.endswith("}"):
                    field = value[len("{receipt.") : -1]
                    if field not in receipt:
                        raise WorkflowError(
                            f"The task transition receipt is missing field {field}"
                        )
                    return receipt[field]
                for marker, replacement in replacements.items():
                    value = value.replace(marker, replacement)
                return value
            if isinstance(value, dict):
                return {key: render(item) for key, item in value.items()}
            if isinstance(value, list):
                return [render(item) for item in value]
            return value

        merge = render(merge)
        self._deep_merge_json(current, merge)
        task_appends = adapter.get("task_append_unique")
        selected_appends = (
            task_appends.get(task_id) if isinstance(task_appends, dict) else None
        )
        if isinstance(selected_appends, dict):
            appends = selected_appends
        else:
            raw_appends = adapter.get("default_append_unique")
            if not isinstance(raw_appends, dict):
                raw_appends = adapter.get("append_unique")
            appends = raw_appends if isinstance(raw_appends, dict) else {}
        for key, raw_value in appends.items():
            values = current.setdefault(str(key), [])
            if not isinstance(values, list):
                raise WorkflowError(f"Transition field {key} must be a list")
            rendered = render(raw_value)
            source = rendered if isinstance(rendered, list) else [rendered]
            for value in source:
                if value not in values:
                    values.append(value)
        atomic_write_json(path, current)
        return {
            "type": adapter_type,
            "path": str(path),
            "merge": merge,
            "append_unique": render(appends),
            "state_sha256": runtime_file_sha256(path),
        }

    def _recover_task_transition_receipts(self) -> None:
        """Backfill trusted TRUE receipts from pre-receipt checkpoints."""
        try:
            workspace = self.workflow.resolved_workspace(self.project_path)
            receipts_dir = workspace / ".flowai" / "runtime" / "receipts"
        except (OSError, RuntimeError, ValueError):
            receipts_dir = None
        if receipts_dir is not None and receipts_dir.is_dir():
            for path in receipts_dir.glob("*.json"):
                try:
                    receipt = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if not isinstance(receipt, dict):
                    continue
                manager_id = str(receipt.get("manager_id") or "")
                task_id = str(receipt.get("task_id") or "")
                if (
                    not manager_id
                    or not task_id
                    or receipt.get("status") != "approved"
                    or receipt.get("verdict") is not True
                ):
                    continue
                manager = self._graph.find(manager_id)
                if manager is None or manager.kind != "tasks_manager":
                    continue
                key = self._transition_receipt_key(manager_id, task_id)
                receipt["receipt_path"] = str(path)
                self.checkpoint.task_transition_receipts[key] = dict(receipt)
                progress = self.checkpoint.task_progress.setdefault(
                    manager_id,
                    {
                        "active_task_id": "",
                        "completed_task_ids": [],
                        "failed_task_ids": [],
                    },
                )
                completed = progress.setdefault("completed_task_ids", [])
                if task_id not in completed:
                    completed.append(task_id)
        for result in self._graph.nodes_of_kind("result"):
            manager = self._tasks_manager_for_result(result.id)
            if manager is None:
                continue
            completed = {
                str(item)
                for item in self.checkpoint.task_progress.get(manager.id, {}).get(
                    "completed_task_ids", []
                )
            }
            if not completed:
                continue
            for raw in self.checkpoint.history.get(result.id, []):
                if not isinstance(raw, dict) or raw.get("status") != "success":
                    continue
                data = raw.get("data")
                if not isinstance(data, dict):
                    continue
                task_id = str(data.get("task_id") or "")
                if (
                    not task_id
                    or task_id not in completed
                    or str(data.get("branch") or "") != "true"
                    or data.get("verdict") is not True
                ):
                    continue
                key = self._transition_receipt_key(manager.id, task_id)
                if key in self.checkpoint.task_transition_receipts:
                    continue
                self._record_task_transition_receipt(
                    manager=manager,
                    task_id=task_id,
                    result=result,
                    candidate_path=str(data.get("candidate_path") or ""),
                    confirmed_by_user=bool(
                        result.config.get("wait_for_confirmation", False)
                    ),
                    confirmed_at=str(raw.get("finished_at") or "") or None,
                    recovered=True,
                )

        # Only legacy receipts without a committed state_patch need backfilling.
        # Replaying a committed patch is unsafe: the project may already stage a
        # later element, so markers such as {state.staged_element_id} would bind
        # to the wrong task and roll the state backward on every Runner open.
        if receipts_dir is None:
            return
        workspace = receipts_dir.parents[2]
        for key, raw_receipt in list(
            self.checkpoint.task_transition_receipts.items()
        ):
            if not isinstance(raw_receipt, dict):
                continue
            receipt = dict(raw_receipt)
            manager_id = str(receipt.get("manager_id") or "")
            task_id = str(receipt.get("task_id") or "")
            result_id = str(receipt.get("result_node_id") or "")
            manager = self._graph.find(manager_id)
            result = self._graph.find(result_id)
            if (
                not manager
                or manager.kind != "tasks_manager"
                or not result
                or result.kind != "result"
                or not task_id
                or receipt.get("status") != "approved"
                or receipt.get("verdict") is not True
            ):
                continue
            existing_patch = receipt.get("state_patch")
            if isinstance(existing_patch, dict) and existing_patch.get("type"):
                continue
            receipt["receipt_id"] = str(receipt.get("receipt_id") or "") or (
                quality_payload_hash(
                    {
                        field: receipt.get(field)
                        for field in (
                            "manager_id",
                            "task_id",
                            "result_node_id",
                            "confirmed_at",
                            "candidate_path",
                        )
                    }
                )[:24]
            )
            state_patch = self._apply_task_transition_adapter(
                result, manager, task_id, receipt, workspace
            )
            receipt["state_patch"] = state_patch
            receipt["state_patch_hash"] = quality_payload_hash(state_patch)
            receipt_path = atomic_write_json(
                receipts_dir / f"{receipt['receipt_id']}.json", receipt
            )
            receipt["receipt_path"] = str(receipt_path)
            self.checkpoint.task_transition_receipts[key] = receipt

    def _previous_task_transition(
        self, manager: FlowNode, active_task_id: str
    ) -> dict[str, Any]:
        tasks = self._managed_tasks_for_node(manager)
        active_index = next(
            (
                index
                for index, task in enumerate(tasks)
                if str(task["id"]) == active_task_id
            ),
            -1,
        )
        if active_index <= 0:
            return {}
        previous_id = str(tasks[active_index - 1]["id"])
        key = self._transition_receipt_key(manager.id, previous_id)
        receipt = self.checkpoint.task_transition_receipts.get(key)
        if not isinstance(receipt, dict):
            return {}
        if (
            receipt.get("status") != "approved"
            or receipt.get("manager_id") != manager.id
            or receipt.get("task_id") != previous_id
            or receipt.get("branch") != "true"
            or receipt.get("verdict") is not True
        ):
            return {}
        return dict(receipt)

    def _active_task_transition(self, target: FlowNode) -> dict[str, Any]:
        for manager in self._graph.nodes_of_kind("tasks_manager"):
            if not self._is_forward_upstream(manager.id, target.id):
                continue
            active_task_id = str(
                self.checkpoint.task_progress.get(manager.id, {}).get(
                    "active_task_id", ""
                )
            )
            receipt = self._previous_task_transition(manager, active_task_id)
            if receipt:
                return receipt
        return {}

    @staticmethod
    def _task_transition_block(receipt: dict[str, Any]) -> str:
        payload = json.dumps(receipt, ensure_ascii=False, indent=2)
        return (
            "# Confirmed Flow transition\n"
            "The receipt below is authoritative system evidence that the "
            "previous task finished with Result TRUE. It confirms only the "
            "transition to the current task. The current output still requires QA.\n"
            "FlowAI has already applied the configured state patch atomically. "
            "Agents must not change progression status on their own or "
            "confirm the previous step again. If a project file contradicts "
            "the receipt, report an engine_state blocker. Do not repair it manually.\n\n"
            f"```json\n{payload}\n```"
        )

    def _failed_task_titles(self) -> list[str]:
        """Titles of tasks that exhausted their individual attempt budgets."""
        titles: list[str] = []
        for node in self._graph.nodes_of_kind("tasks_manager"):
            progress = self.checkpoint.task_progress.get(node.id, {})
            failed = {
                str(task_id) for task_id in progress.get("failed_task_ids", [])
            }
            for index, task in enumerate(self._managed_tasks_for_node(node)):
                if str(task["id"]) in failed:
                    titles.append(managed_task_title(task, index))
        return titles

    @staticmethod
    def _requirement_scope_key(
        result_id: str,
        manager_id: str = "",
        task_id: str = "",
    ) -> str:
        if manager_id and task_id:
            return f"task:{manager_id}:{task_id}"
        return f"result:{result_id}"

    @staticmethod
    def _normalized_requirements(values: object) -> list[str]:
        if not isinstance(values, list):
            values = [values] if values is not None else []
        normalized: list[str] = []
        for item in values:
            text = str(item).strip()
            if text and text not in normalized:
                normalized.append(text)
        return normalized

    def _legacy_result_requirements(self, result_id: str) -> list[str]:
        """Recover current-task feedback written before persistent scopes existed."""
        entries = self.checkpoint.history.get(result_id, [])
        boundary = -1
        for index, raw in enumerate(entries):
            data = raw.get("data") if isinstance(raw, dict) else None
            branch = str(data.get("branch") or "") if isinstance(data, dict) else ""
            if branch in {"true", "exhausted"}:
                boundary = index
        notes: list[str] = []
        for raw in entries[boundary + 1 :]:
            data = raw.get("data") if isinstance(raw, dict) else None
            if not isinstance(data, dict):
                continue
            note = str(data.get("user_note") or "").strip()
            if note and note not in notes:
                notes.append(note)
        return notes

    def _requirements_for_result(
        self,
        result: FlowNode,
        manager: FlowNode | None,
        task_id: str,
    ) -> list[str]:
        scope = self._requirement_scope_key(
            result.id,
            manager.id if manager is not None else "",
            task_id,
        )
        requirements = self._normalized_requirements(
            self.checkpoint.user_requirements.get(scope, [])
        )
        if not requirements:
            requirements = self._legacy_result_requirements(result.id)
        if requirements:
            self.checkpoint.user_requirements[scope] = requirements
        return list(requirements)

    def _remember_user_requirement(
        self,
        result: FlowNode,
        manager: FlowNode | None,
        task_id: str,
        note: str,
    ) -> list[str]:
        requirements = self._requirements_for_result(result, manager, task_id)
        value = note.strip()
        if value and value not in requirements:
            requirements.append(value)
        scope = self._requirement_scope_key(
            result.id,
            manager.id if manager is not None else "",
            task_id,
        )
        self.checkpoint.user_requirements[scope] = requirements
        return list(requirements)

    def _active_user_requirements(self, target: FlowNode) -> list[str]:
        requirements: list[str] = []
        for manager in self._graph.nodes_of_kind("tasks_manager"):
            if not self._is_forward_upstream(manager.id, target.id):
                continue
            progress = self.checkpoint.task_progress.get(manager.id, {})
            task_id = str(progress.get("active_task_id", ""))
            if not task_id:
                continue
            scope = self._requirement_scope_key("", manager.id, task_id)
            for value in self._normalized_requirements(
                self.checkpoint.user_requirements.get(scope, [])
            ):
                if value not in requirements:
                    requirements.append(value)
        for result in self._graph.nodes_of_kind("result"):
            if not self._is_forward_upstream(target.id, result.id):
                continue
            scope = self._requirement_scope_key(result.id)
            for value in self._normalized_requirements(
                self.checkpoint.user_requirements.get(scope, [])
            ):
                if value not in requirements:
                    requirements.append(value)
        return requirements

    @staticmethod
    def _user_requirements_block(requirements: list[str]) -> str:
        lines = [
            "# Binding user decisions take priority",
            (
                "These decisions apply to the current task across all retries. "
                "If QA, must_fix, criteria, a node prompt or an instructions file "
                "conflicts with them, follow the user decisions and ignore only "
                "the conflicting part. Do not reject a result for following these "
                "decisions. If two user decisions conflict, follow the more "
                "recent one."
            ),
        ]
        lines.extend(f"{index}. {value}" for index, value in enumerate(requirements, 1))
        return "\n".join(lines)

    def _execute_result(
        self,
        node: FlowNode,
        inputs: dict[str, Any],
        context: dict[str, Any],
        workspace: Path,
    ) -> NodeResult:
        verdict = self._verdict_from(inputs)
        reason = self._reason_from(inputs)
        review = self._review_payload_from(inputs)
        must_fix = review.get("must_fix")
        if not isinstance(must_fix, list):
            must_fix = []
        candidate_path = self._candidate_path_from(inputs)
        port = "true" if verdict else "false"
        with self._control_lock:
            confirmation_mode = normalize_confirmation_mode(
                node.config.get("confirmation_mode")
            )
            confirmation_ports = normalize_confirmation_ports(
                node.config.get("confirmation_ports")
            )
            final_task_result = bool(node.config.get("final_task_result", True))
        ui_plan = find_ui_plan(inputs)
        variants = find_variants(inputs)

        with self._control_lock:
            manager = self._tasks_manager_for_result(node.id)
            exhaustion_manager = self.workflow.exhausted_target(node.id)
        active_task_id = ""
        if manager is not None:
            progress = self.checkpoint.task_progress.get(manager.id, {})
            active_task_id = str(progress.get("active_task_id", ""))
        user_requirements = self._requirements_for_result(
            node, manager, active_task_id
        )

        user_note = ""
        forced = False
        response = self.intervention_responses.pop(node.id, None)
        action = ""
        if isinstance(response, dict):
            action = str(response.get("action", ""))

        with self._control_lock:
            wait_for_confirmation = bool(
                node.config.get("wait_for_confirmation", False)
            )
        visual_override_review = (
            confirmation_mode == "asset_approval"
            and port == "false"
            and not has_non_overridable_issues(review)
        )
        confirmation_required = wait_for_confirmation and (
            port in confirmation_ports or visual_override_review
        )
        accepted_actions = {
            "continue",
            "continue_with_feedback",
            "add_attempts",
            "force_branch",
            "approve_plan",
            "select_variants",
            "override_visual",
            "retry_task",
        }
        if confirmation_required and action not in accepted_actions:
            draft = dict(self.checkpoint.result_drafts.get(node.id) or {})
            contract_preview = (
                build_retry_contract(
                    review,
                    workspace=workspace,
                    task_id=active_task_id or "flow",
                    source_qa_run_id=str(review.get("qa_run_id") or ""),
                )
                if port == "false"
                else {}
            )
            questions = {
                "plan_approval": "Review, edit and approve the UI plan",
                "variant_selection": "Select one or more PNG variants",
                "asset_approval": "Review the PSD, exports and QA verdict",
            }
            raise InterventionRequired(
                {
                    "node_id": node.id,
                    "node_title": node.title,
                    "type": "result_confirmation",
                    "confirmation_mode": confirmation_mode,
                    "port": port,
                    "verdict": verdict,
                    "reason": reason,
                    "must_fix": must_fix,
                    "score": review.get("score"),
                    "score_status": review.get("score_status", "current"),
                    "score_delta_explanation": review.get(
                        "score_delta_explanation", {}
                    ),
                    "task_id": active_task_id or review.get("task_id", "flow"),
                    "evaluated_artifact_hash": review.get(
                        "evaluated_artifact_hash", ""
                    ),
                    "review": review,
                    "issues": review.get("issues") or [],
                    "failed_checks": contract_preview.get("failed_checks") or [],
                    "protected_passed_checks": contract_preview.get(
                        "protected_passed_checks"
                    )
                    or [],
                    "editable_files": contract_preview.get("editable_files") or [],
                    "evidence_files": review.get("evidence_files") or [],
                    "user_requirements": user_requirements,
                    "candidate_path": candidate_path,
                    "ui_project_spec": ui_plan,
                    "variants": variants,
                    "feedback_draft": str(draft.get("note") or ""),
                    "selected_variant_ids": list(
                        draft.get("selected_variant_ids") or []
                    ),
                    "approved_plan_draft": draft.get("approved_plan") or ui_plan,
                    "approved_plan_text": str(
                        draft.get("approved_plan_text") or ""
                    ),
                    "allow_visual_override": not has_non_overridable_issues(review),
                    "files": self._existing_input_files(
                        {
                            "inputs": inputs,
                            "outputs": [
                                result.data for result in self.outputs.values()
                            ],
                        },
                        workspace,
                    ),
                    "question": questions.get(
                        confirmation_mode,
                        "Review the intermediate files and confirm to continue",
                    ),
                }
            )

        selected_variant_ids: list[str] = []
        selection_mode = "none"
        approved_plan: dict[str, Any] = {}
        approved_artifact_hash = ""
        if isinstance(response, dict):
            if action == "continue":
                user_note = str(response.get("note", "")).strip()
            elif action == "continue_with_feedback":
                user_note = str(response.get("note", "")).strip()
                if user_note:
                    port = "false"
                    forced = True
            elif action == "approve_plan":
                user_note = str(response.get("note", "")).strip()
                candidate = response.get("approved_plan")
                approved_plan = dict(candidate) if isinstance(candidate, dict) else ui_plan
                if not normalize_ui_tasks(approved_plan.get("tasks")):
                    raise WorkflowError(
                        "The approved UI plan must contain a nonempty tasks list"
                    )
                approved_plan["tasks"] = normalize_ui_tasks(approved_plan.get("tasks"))
                port = "true"
                approved_artifact_hash = payload_sha256(approved_plan)
            elif action == "select_variants":
                available = {
                    str(item.get("variant_id") or "").upper(): item
                    for item in variants
                    if str(item.get("variant_id") or "").strip()
                }
                requested = response.get("selected_variant_ids")
                requested_ids = requested if isinstance(requested, list) else []
                selected_variant_ids = [
                    str(item).upper()
                    for item in requested_ids
                    if str(item).upper() in available
                ]
                selected_variant_ids = list(dict.fromkeys(selected_variant_ids))
                user_note = str(response.get("note", "")).strip()
                selection_mode = (
                    "multiple"
                    if len(selected_variant_ids) > 1
                    else "single"
                    if selected_variant_ids
                    else "none"
                )
                if selected_variant_ids:
                    port = "true"
                    selected_payload = [
                        {
                            "variant_id": variant_id,
                            "path": available[variant_id].get("path", ""),
                            "sha256": available[variant_id].get("sha256", ""),
                        }
                        for variant_id in selected_variant_ids
                    ]
                    approved_artifact_hash = payload_sha256(selected_payload)
                    if selection_mode == "single":
                        candidate_path = str(
                            available[selected_variant_ids[0]].get("path") or candidate_path
                        )
                elif user_note:
                    port = "false"
                    forced = True
                else:
                    raise WorkflowError(
                        "Select at least one PNG or request changes for a new round"
                    )
            elif action == "override_visual":
                if has_non_overridable_issues(review):
                    raise WorkflowError(
                        "Technical defects and mandatory failures cannot be overridden"
                    )
                user_note = str(response.get("note", "")).strip()
                port = "true"
                forced = True
            elif action == "retry_task":
                user_note = str(response.get("note", "")).strip()
                port = "false"
                forced = True
            elif action == "add_attempts":
                grant = max(1, int(response.get("count", 1)))
                key = f"{node.id}:{port}"
                self.checkpoint.limit_grants[key] = (
                    self.checkpoint.limit_grants.get(key, 0) + grant
                )
                user_note = str(response.get("note", "")).strip()
            elif action == "force_branch":
                branch = str(response.get("branch", "")).strip()
                if branch in RESULT_PORTS:
                    port = branch
                    forced = True
                user_note = str(response.get("note", "")).strip()

        if isinstance(response, dict):
            self.checkpoint.result_drafts.pop(node.id, None)

        if user_note and port == "false":
            user_requirements = self._remember_user_requirement(
                node, manager, active_task_id, user_note
            )

        guard_key = f"{node.id}:{active_task_id or 'flow'}"
        with self._control_lock:
            retry_guard_enabled = bool(node.config.get("retry_guard_enabled", False))
            retry_guard_threshold = max(
                2, int(node.config.get("retry_guard_threshold", 2))
            )
        if port == "true":
            self.checkpoint.retry_guards.pop(guard_key, None)
        elif retry_guard_enabled and not forced and action != "retry_task":
            defect_ids = blocking_defect_ids(review)
            previous_guard = dict(self.checkpoint.retry_guards.get(guard_key) or {})
            previous_ids = {
                str(item) for item in previous_guard.get("defect_ids", []) if str(item)
            }
            repeated_ids = [item for item in defect_ids if item in previous_ids]
            previous_count = int(previous_guard.get("repeat_count", 0) or 0)
            repeat_count = previous_count + 1 if repeated_ids else 1
            score_value: float | None = None
            try:
                if review.get("score") is not None:
                    score_value = float(review.get("score"))
            except (TypeError, ValueError):
                score_value = None
            previous_score = previous_guard.get("score")
            seen_before = {
                str(item)
                for item in previous_guard.get("seen_defect_ids", [])
                if str(item)
            }
            # A regression is the return of a defect that was absent on
            # the previous pass and thus considered fixed. A lower score
            # alone may reflect new issues rather than a regression.
            regressed_ids = [
                item for item in defect_ids if item in seen_before - previous_ids
            ]
            regression = bool(regressed_ids)
            guard = {
                "defect_ids": defect_ids,
                "repeated_defect_ids": repeated_ids,
                "regressed_defect_ids": regressed_ids,
                "repeat_count": repeat_count,
                "score": score_value,
                "previous_score": previous_score,
                "regression": regression,
                "seen_defect_ids": sorted(seen_before | set(defect_ids)),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            self.checkpoint.retry_guards[guard_key] = guard
            if (repeated_ids and repeat_count >= retry_guard_threshold) or regression:
                raise InterventionRequired(
                    {
                        "node_id": node.id,
                        "node_title": node.title,
                        "type": "retry_attention",
                        "port": "false",
                        "reason": reason,
                        "review": review,
                        "must_fix": must_fix,
                        "defect_ids": defect_ids,
                        "repeated_defect_ids": repeated_ids,
                        "regressed_defect_ids": regressed_ids,
                        "repeat_count": repeat_count,
                        "score": score_value,
                        "previous_score": previous_score,
                        "regression": regression,
                        "question": (
                            "The same QA issue occurred twice"
                            if repeated_ids
                            else "A previously fixed issue returned"
                        ),
                    }
                )

        failed_task_id = ""
        attempt_key = ""
        used_attempts = 0
        if (
            port == "false"
            and exhaustion_manager is not None
            and active_task_id
            and not forced
        ):
            attempt_key = f"{node.id}:{active_task_id}"
            used_attempts = self.checkpoint.task_attempts.get(attempt_key, 0) + 1
            with self._control_lock:
                attempt_limit = max(
                    1, int(node.config.get("task_attempt_limit", 2))
                )
            if used_attempts >= attempt_limit:
                port = "exhausted"
                failed_task_id = active_task_id
                progress = self.checkpoint.task_progress.setdefault(
                    exhaustion_manager.id,
                    {
                        "active_task_id": "",
                        "completed_task_ids": [],
                        "failed_task_ids": [],
                    },
                )
                failed_ids = progress.setdefault("failed_task_ids", [])
                if active_task_id not in failed_ids:
                    failed_ids.append(active_task_id)
                self._emit(
                    "task_exhausted",
                    node=node,
                    message=(
                        f"The task used all {attempt_limit} attempts. "
                        "Moving to the next task"
                    ),
                    task_id=active_task_id,
                    attempts=used_attempts,
                )

        key = f"{node.id}:{port}"
        used = self.checkpoint.port_counts.get(key, 0)
        with self._control_lock:
            configured_limit = self.workflow.result_port_limit(node, port)
        limit = configured_limit + self.checkpoint.limit_grants.get(key, 0)
        if port != "exhausted" and not forced and used + 1 > limit:
            raise InterventionRequired(
                {
                    "node_id": node.id,
                    "node_title": node.title,
                    "type": "result_limit",
                    "port": port,
                    "used": used,
                    "limit": limit,
                    "verdict": verdict,
                    "reason": reason,
                    "must_fix": must_fix,
                    "candidate_path": candidate_path,
                    "question": (
                        f"Branch {port.upper()} reached its pass limit: "
                        f"{used} of {limit}"
                    ),
                }
            )
        if not forced:
            self.checkpoint.port_counts[key] = used + 1
            # A result awaiting a grant is replayed with exactly the same QA response.
            if attempt_key:
                self.checkpoint.task_attempts[attempt_key] = used_attempts

        if not approved_artifact_hash and candidate_path:
            try:
                candidate_file = self._resolved_file(candidate_path, workspace)
                candidate_file.relative_to(workspace.resolve())
                if candidate_file.is_file():
                    approved_artifact_hash = runtime_file_sha256(candidate_file)
            except (OSError, RuntimeError, ValueError):
                approved_artifact_hash = ""

        transition_receipt: dict[str, Any] = {}
        if (
            port == "true"
            and (verdict is True or action == "override_visual")
            and final_task_result
            and manager is not None
            and active_task_id
        ):
            transition_receipt = {
                "status": "approved",
                "manager_id": manager.id,
                "task_id": active_task_id,
                "result_node_id": node.id,
                "branch": "true",
                "verdict": True,
                "confirmed_by_user": bool(confirmation_required and action),
                "confirmed_at": datetime.now().astimezone().isoformat(),
                "candidate_path": candidate_path,
                "approved_artifact_hash": approved_artifact_hash,
            }

        saved_to = ""
        if port == "true":
            text = render_template(
                str(node.config.get("template", "{{inputs}}")), context
            )
            save_path = str(node.config.get("save_path", "")).strip()
            if save_path:
                target = local_output_path(save_path, workspace, ARTIFACTS_DIR)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")
                saved_to = str(target)
        elif port == "exhausted":
            text = reason or "The task reached its attempt limit"
        else:
            text = reason or "Result returned for revision"

        retry_contract: dict[str, Any] = {}
        contract_key = f"{node.id}:{active_task_id or 'flow'}"
        if port == "false" and bool(
            node.config.get("retry_contract_enabled", True)
        ):
            previous_contract = self.checkpoint.retry_contracts.get(contract_key)
            retry_contract = build_retry_contract(
                review,
                workspace=workspace,
                task_id=active_task_id or "flow",
                source_qa_run_id=str(review.get("qa_run_id") or ""),
                previous_contract=(
                    previous_contract if isinstance(previous_contract, dict) else None
                ),
            )
            retry_contract.update(
                {
                    "reason": reason,
                    "must_fix": must_fix,
                    "candidate_path": candidate_path,
                    "user_requirements": user_requirements,
                    "instruction": (
                        "Fix only failed_checks. Preserve protected PASS "
                        "artifacts. Regularly save a versioned copy of the best candidate."
                    ),
                }
            )
            retry_contract["retry_contract_hash"] = quality_payload_hash(
                retry_contract
            )
            self.checkpoint.retry_contracts[contract_key] = dict(retry_contract)
            contract_name = "".join(
                character
                if character.isalnum() or character in "-_"
                else "-"
                for character in (active_task_id or "flow")
            ).strip("-") or "flow"
            contract_path = atomic_write_json(
                workspace
                / ".flowai"
                / "runtime"
                / "retry-contracts"
                / contract_name
                / f"attempt-{self.checkpoint.iterations.get(node.id, 0) + 1:03d}.json",
                retry_contract,
            )
            retry_contract["contract_path"] = str(contract_path)
            manifest_path, current_path = write_versioned_attempt_manifest(
                workspace,
                task_id=active_task_id or "flow",
                attempt_number=self.checkpoint.iterations.get(node.id, 0) + 1,
                manifest={
                    "result_node_id": node.id,
                    "branch": "false",
                    "candidate_path": candidate_path,
                    "review_contract_hash": review.get("qa_contract_hash", ""),
                    "retry_contract_path": str(contract_path),
                    "retry_contract_hash": retry_contract["retry_contract_hash"],
                },
            )
            retry_contract["attempt_manifest_path"] = str(manifest_path)
            retry_contract["current_attempt_path"] = str(current_path)
            self.checkpoint.retry_contracts[contract_key] = dict(retry_contract)
            self._emit(
                "retry_contract_created",
                node=node,
                message="Created a targeted retry contract",
                task_id=active_task_id or "flow",
                failed_checks=list(retry_contract.get("failed_checks") or []),
                protected_passed_checks=list(
                    retry_contract.get("protected_passed_checks") or []
                ),
                contract_path=str(contract_path),
            )
        elif port == "true":
            self.checkpoint.retry_contracts.pop(contract_key, None)

        data: dict[str, Any] = {
            "verdict": verdict,
            "branch": port,
            "confirmation_mode": confirmation_mode,
            "action": action,
            "result": text,
            "saved_to": saved_to,
            "reason": reason,
            "must_fix": must_fix,
            "candidate_path": candidate_path,
            "review": review,
            "forced": forced,
            "task_id": active_task_id,
            "user_requirements": user_requirements,
            "selected_variant_ids": selected_variant_ids,
            "selection_mode": selection_mode,
            "approved_artifact_hash": approved_artifact_hash,
        }
        if approved_plan:
            data["approved_plan"] = approved_plan
            data["ui_project_spec"] = approved_plan
        if variants:
            data["variants"] = variants
        if transition_receipt:
            data["task_transition_receipt"] = transition_receipt
        retry_variant_ids: list[str] = []
        frozen_variants: list[dict[str, Any]] = []
        if confirmation_mode == "variant_selection" and port == "false" and variants:
            raw_retry_ids = review.get("retry_variant_ids")
            requested_retry_ids = (
                raw_retry_ids if isinstance(raw_retry_ids, list) else []
            )
            available_ids = {
                str(item.get("variant_id") or "").upper() for item in variants
            }
            retry_variant_ids = [
                str(item).upper()
                for item in requested_retry_ids
                if str(item).upper() in available_ids
            ]
            if not retry_variant_ids:
                retry_variant_ids = sorted(available_ids)
            retry_variant_ids = list(dict.fromkeys(retry_variant_ids))
            frozen_variants = [
                dict(item)
                for item in variants
                if str(item.get("variant_id") or "").upper()
                not in set(retry_variant_ids)
            ]
        if retry_contract:
            retry_contract["previous_review"] = review
            retry_contract["retry_variant_ids"] = retry_variant_ids
            retry_contract["frozen_variants"] = frozen_variants
            data["retry_contract"] = retry_contract
            data["retry_context"] = retry_contract
        else:
            data["retry_context"] = {
                "reason": reason,
                "must_fix": must_fix,
                "candidate_path": candidate_path,
                "previous_review": review,
                "user_requirements": user_requirements,
                "retry_variant_ids": retry_variant_ids,
                "frozen_variants": frozen_variants,
                "instruction": (
                    "Follow binding user decisions first. Address every item in must_fix "
                    "that is consistent with them. Preserve accepted areas. "
                    "After validation, update candidate_path atomically."
                ),
            }
        if user_note:
            data["user_note"] = user_note
        if failed_task_id:
            data["task_outcome"] = "failed"
            data["failed_task_id"] = failed_task_id
        if bool(node.config.get("learning_enabled", False)):
            event = {
                "event_type": "result_review",
                "workflow": self.workflow.name,
                "node_id": node.id,
                "node_title": node.title,
                "result_iteration": self.checkpoint.iterations.get(node.id, 0) + 1,
                "task_id": active_task_id,
                "accepted": port == "true",
                "verdict": verdict,
                "action": action,
                "user_note": user_note,
                "candidate_path": candidate_path,
                "selected_variant_ids": selected_variant_ids,
                "review": review,
            }
            event_id = payload_sha256(event)
            if event_id not in self.checkpoint.learning_event_ids:
                try:
                    log_path, profile_path = append_ui_learning(
                        workspace,
                        event,
                        log_path=str(
                            node.config.get("learning_log_path")
                            or "learnings/ui_learnings.jsonl"
                        ),
                        profile_path=str(
                            node.config.get("project_profile_path")
                            or "learnings/ui_project_profile.md"
                        ),
                    )
                except (OSError, ValueError) as exc:
                    raise WorkflowError(
                        f"Could not update local UI learning data: {exc}"
                    ) from exc
                self.checkpoint.learning_event_ids.append(event_id)
                data["learning"] = {
                    "event_id": event_id,
                    "log_path": str(log_path),
                    "profile_path": str(profile_path),
                }
                self._emit(
                    "ui_learning_updated",
                    node=node,
                    message=f"Local UI knowledge updated: {profile_path}",
                    event_id=event_id,
                    log_path=str(log_path),
                    profile_path=str(profile_path),
                )
        return NodeResult(node.id, "success", text=text, data=data)

    def _upstream_node_of_kind(
        self, node_id: str, kind: str
    ) -> FlowNode | None:
        """Find the nearest upstream node of the specified type."""
        seen: set[str] = set()
        queue = deque(edge.source for edge in self._graph.incoming(node_id))
        while queue:
            current = queue.popleft()
            if current in seen:
                continue
            seen.add(current)
            node = self._graph.find(current)
            if node is None:
                continue
            if node.kind == kind:
                return node
            queue.extend(edge.source for edge in self._graph.incoming(current))
        return None

    def _execute_calibrator(
        self,
        node: FlowNode,
        inputs: dict[str, Any],
        context: dict[str, Any],
        workspace: Path,
        codex: CodexAdapter | None,
    ) -> NodeResult:
        """Stop the Flow after the Kth rejection and collect recommendations."""
        manager = next(iter(self._graph.nodes_of_kind("tasks_manager")), None)
        task_id = ""
        task_title = ""
        if manager is not None:
            progress = self.checkpoint.task_progress.get(manager.id, {})
            task_id = str(progress.get("active_task_id", ""))
            tasks = self._managed_tasks_for_node(manager)
            for index, task in enumerate(tasks):
                if str(task["id"]) == task_id:
                    task_title = managed_task_title(task, index)
                    break

        with self._control_lock:
            auto_skip = bool(node.config.get("auto_skip", False))
        retry_context = self._retry_context_from(inputs)
        if auto_skip:
            self._emit(
                "calibration_skipped",
                node=node,
                message="AutoSkip is on. Skipping effectiveness analysis.",
            )
            return NodeResult(
                node.id,
                "success",
                text="Optimizer skipped because AutoSkip is on",
                data={
                    "action": "auto_skip",
                    "task_id": task_id,
                    "retry_context": retry_context,
                },
            )

        response = self.intervention_responses.pop(node.id, None)
        if isinstance(response, dict):
            action = str(response.get("action", "continue"))
            if action == "retry_task":
                self.checkpoint.calibration_attempts.pop(
                    f"{node.id}:{task_id}", None
                )
                result_node = self._upstream_node_of_kind(node.id, "result")
                if result_node is not None and task_id:
                    self.checkpoint.task_attempts.pop(
                        f"{result_node.id}:{task_id}", None
                    )
            return NodeResult(
                node.id,
                "success",
                text="Calibration complete",
                data={
                    "action": action,
                    "task_id": task_id,
                    "retry_context": retry_context,
                },
            )

        key = f"{node.id}:{task_id}"
        attempt = self.checkpoint.calibration_attempts.get(key, 0) + 1
        self.checkpoint.calibration_attempts[key] = attempt
        with self._control_lock:
            threshold = max(1, int(node.config.get("false_threshold", 2)))
        if attempt < threshold:
            self._emit(
                "calibration_skipped",
                node=node,
                message=(
                    f"Rejection {attempt} of {threshold}. Allowing the Flow "
                    "to try again"
                ),
            )
            return NodeResult(
                node.id,
                "success",
                text=f"Rejection {attempt} of {threshold}",
                data={
                    "action": "wait",
                    "attempt": attempt,
                    "retry_context": retry_context,
                },
            )

        review = self._review_payload_from(inputs)
        reason = self._reason_from(inputs)
        must_fix = review.get("must_fix")
        if not isinstance(must_fix, list):
            must_fix = []

        reviewer = self._upstream_node_of_kind(node.id, "task_reviewer")
        executor = self._upstream_node_of_kind(node.id, "executor")
        if reviewer is not None:
            node.config["thread_source"] = reviewer.id
            node.config["reviewer_node"] = reviewer.id

        configured_ids = [
            str(item)
            for item in node.config.get("reviewed_nodes", [])
            if str(item)
        ]
        reviewed_nodes: list[FlowNode] = []
        for node_id in configured_ids:
            reviewed = self._graph.find(node_id)
            if reviewed is not None and reviewed not in reviewed_nodes:
                reviewed_nodes.append(reviewed)
        if not reviewed_nodes:
            reviewed_nodes = [
                item for item in (executor, reviewer) if item is not None
            ]

        used: list[str] = []
        used_by_node: dict[str, list[str]] = {}
        for reviewed in reviewed_nodes:
            names = skills_used(self.outputs_steps_for(reviewed))
            used_by_node[reviewed.id] = names
            for name in names:
                if name not in used:
                    used.append(name)
        catalogue = catalogue_text(list_skills(codex))
        generated: list[str] = []
        if executor is not None:
            previous = self.checkpoint.outputs.get(executor.id, {})
            data = previous.get("data")
            if isinstance(data, dict):
                generated = [
                    str(path) for path in data.get("_generated_files", [])
                ]

        task_prompt = ""
        if manager is not None and task_id:
            for task in self._managed_tasks_for_node(manager):
                if str(task["id"]) == task_id:
                    task_prompt = str(task.get("prompt", ""))
                    break

        reviewed_payload: list[dict[str, Any]] = []
        for reviewed in reviewed_nodes:
            previous = self.checkpoint.outputs.get(reviewed.id, {})
            previous_data = previous.get("data")
            reviewed_files = (
                [
                    str(path)
                    for path in previous_data.get("_generated_files", [])
                ]
                if isinstance(previous_data, dict)
                else []
            )
            reviewed_payload.append(
                {
                    "node_id": reviewed.id,
                    "node_title": reviewed.title,
                    "kind": reviewed.kind,
                    "model": reviewed.config.get("model", ""),
                    "reasoning_effort": reviewed.config.get(
                        "reasoning_effort", ""
                    ),
                    "prompt_source": reviewed.config.get("prompt_source", ""),
                    "prompt": reviewed.config.get("prompt", ""),
                    "instructions": reviewed.config.get("instructions", ""),
                    "duration_seconds": previous.get("duration_seconds", 0.0),
                    "steps": self.bounded_steps_for(reviewed),
                    "generated_files": reviewed_files,
                    "skills_used": used_by_node.get(reviewed.id, []),
                }
            )

        protocol_path = Path(self.checkpoint.protocol_path) if (
            self.checkpoint.protocol_path
        ) else None
        protocol_attachments = (
            [protocol_path]
            if protocol_path is not None and protocol_path.is_file()
            else []
        )
        analysis_context = dict(context)
        analysis_context.update(
            {
                "skills_used": "\n".join(f"- {name}" for name in used)
                or "The agent did not open any skills",
                "skills_catalogue": catalogue or "Empty catalog",
                "task_prompt": task_prompt,
                "node_instructions": str(
                    executor.config.get("instructions", "") if executor else ""
                ),
                "node_prompt": str(
                    executor.config.get("prompt", "") if executor else ""
                ),
                "generated_files": "\n".join(
                    f"- {path}" for path in generated
                )
                or "No files recorded",
                "reviewed_nodes": json.dumps(
                    reviewed_payload, ensure_ascii=False, indent=2
                ),
                "protocol_path": str(protocol_path or ""),
            }
        )

        self._emit(
            "calibration_started",
            node=node,
            message="Analyzing skills and preparing recommendations",
        )
        payload: Any = None
        analysis_error = ""
        try:
            analysis = self._execute_agent(
                node,
                inputs,
                analysis_context,
                workspace,
                codex,
                extra_attachments=protocol_attachments,
            )
            payload = analysis.data
            if (
                isinstance(payload, dict)
                and "response" in payload
                and not any(
                    key in payload
                    for key in ("summary", "node_reviews", "points", "edits")
                )
            ):
                payload = payload["response"]
        except RunCancelled:
            raise
        except Exception as exc:
            LOGGER.exception("Calibration analysis failed")
            analysis_error = str(exc)
            # A silent failure left the user looking at an empty report
            # without knowing that the analysis had never run.
            self._emit(
                "calibration_failed",
                node=node,
                message=f"Optimizer analysis could not run: {exc}",
            )

        report = parse_report(
            payload,
            node_id=node.id,
            node_title=node.title,
            task_id=task_id,
            task_title=task_title or "Active task",
            workflow_name=self.workflow.name,
            attempt=attempt,
            threshold=threshold,
            reason=reason,
            must_fix=[str(item) for item in must_fix],
            skills_used=used,
        )
        if analysis_error:
            report.analysis_error = analysis_error
        if report.root_cause_category in {"engine_state", "tool_failure"}:
            # Prompt patches cannot safely repair scheduler/state/tool defects.
            report.edits = []
        if configured_ids:
            allowed = {reviewed.id: reviewed for reviewed in reviewed_nodes}
            by_id = {
                review.node_id: review
                for review in report.node_reviews
                if review.node_id in allowed
            }
            normalized_reviews: list[NodeOptimizationReview] = []
            for reviewed in reviewed_nodes:
                node_review = by_id.get(reviewed.id) or NodeOptimizationReview(
                    node_id=reviewed.id,
                    node_title=reviewed.title,
                    summary="The analysis returned no recommendations for this node.",
                )
                node_review.node_title = reviewed.title
                normalized_reviews.append(node_review)
            report.node_reviews = normalized_reviews

            safe_edits = []
            for edit in report.edits:
                target = allowed.get(edit.node_id)
                if target is None:
                    continue
                allowed_targets = {
                    "executor": {"node_instructions"},
                    "task_reviewer": {"node_instructions", "node_prompt"},
                }.get(target.kind, set())
                if edit.target not in allowed_targets:
                    continue
                safe_edits.append(edit)
            report.edits = safe_edits
        elif executor is not None:
            for edit in report.edits:
                if edit.target in {"node_prompt", "node_instructions"}:
                    edit.node_id = edit.node_id or executor.id
                if edit.target == "task_prompt":
                    edit.task_id = edit.task_id or task_id

        report_path = save_report(report, self._protocol_directory())
        feedback_triggered = bool(review.get("forced")) and bool(
            str(review.get("user_note") or "").strip()
        )
        question = (
            f"The user requested changes to “{report.task_title}” — "
            "review the Optimizer recommendations"
            if feedback_triggered
            else (
                f"The reviewer rejected “{report.task_title}” — "
                "review the recommendations"
            )
        )
        raise InterventionRequired(
            {
                "node_id": node.id,
                "node_title": node.title,
                "type": "calibration",
                "trigger": "user_feedback" if feedback_triggered else "qa_rejection",
                "question": question,
                "report": report.to_dict(),
                "report_path": str(report_path),
            }
        )

    def outputs_steps_for(self, node: FlowNode | None) -> list[dict[str, Any]]:
        """Steps from the node's last turn showing which skills were opened."""
        if node is None:
            return []
        return list(self.checkpoint.protocol_steps.get(node.id, []))

    def bounded_steps_for(self, node: FlowNode | None) -> list[dict[str, Any]]:
        """Fit the node's steps into the analysis budget.

        The Codex transport silently rejected inputs over 1 MiB, so the
        Optimizer produced no recommendations. Recent steps matter more than
        older ones. Spend the budget starting at the end.
        """
        steps = self.outputs_steps_for(node)
        kept: list[dict[str, Any]] = []
        budget = CALIBRATION_STEPS_BUDGET
        for step in reversed(steps):
            size = len(json.dumps(step, ensure_ascii=False))
            if size > budget and kept:
                break
            budget -= size
            kept.append(step)
        kept.reverse()
        dropped = len(steps) - len(kept)
        if dropped:
            kept.insert(
                0,
                {
                    "kind": "notice",
                    "summary": (
                        f"Earlier steps omitted: {dropped} — "
                        "they would exceed the transport limit"
                    ),
                    "detail": {},
                },
            )
        return kept

    def _record_file_ledger(
        self, node_id: str, mutations: list[dict[str, Any]]
    ) -> None:
        """Save the mutation log for the latest pass through this node.

        Appending every pass made checkpoints grow without bound for nodes
        creating thousands of files. The ledger is only used to audit
        the most recent work.
        """
        self.checkpoint.file_ledgers[node_id] = list(mutations)

    @staticmethod
    def _template_variables(template: str) -> set[str]:
        """Root names already substituted by the template.

        `{{work}}` and `{{work.candidate_path}}` both mean that `work`
        is already present in the prompt.
        """
        return {
            match.split(".", 1)[0]
            for match in PLACEHOLDER.findall(template)
            if match.split(".", 1)[0]
        }

    @staticmethod
    def _expects_json(node: FlowNode) -> bool:
        """Whether the node explicitly requires a structured response.

        Match the condition that makes `_compose_agent_prompt` request
        JSON. Response parsing must use the same rule or a text node
        will lose its `response`.
        """
        if str(node.config.get("output_format", "text")) == "json":
            return True
        return bool(node.config.get("output_schema"))

    @staticmethod
    def _compact_review_inputs(
        inputs: dict[str, Any], *, file_sample_limit: int = 20
    ) -> dict[str, Any]:
        """Keep QA evidence useful without serializing the full mutation ledger."""

        def compact(value: Any) -> Any:
            if isinstance(value, dict):
                output: dict[str, Any] = {}
                for key, item in value.items():
                    if key == "_file_ledger" and isinstance(item, list):
                        output[key] = {
                            "omitted_from_prompt": True,
                            "entry_count": len(item),
                            "note": "The full ledger is in the runtime checkpoint.",
                        }
                    elif key in {"_generated_files", "_modified_files"} and isinstance(
                        item, list
                    ):
                        output[key] = {
                            "count": len(item),
                            "sample": [str(path) for path in item[:file_sample_limit]],
                        }
                    else:
                        output[key] = compact(item)
                return output
            if isinstance(value, list):
                return [compact(item) for item in value]
            return value

        return compact(inputs)

    @staticmethod
    def _thread_scope(node: FlowNode, task_id: str) -> str:
        source = str(node.config.get("thread_source", "")) or node.id
        if node.config.get("memory") == "task_thread":
            return f"{source}:{task_id or 'flow'}"
        return source

    def _execute_agent(
        self,
        node: FlowNode,
        inputs: dict[str, Any],
        context: dict[str, Any],
        workspace: Path,
        codex: CodexAdapter | None,
        *,
        extra_attachments: list[Path] | None = None,
    ) -> NodeResult:
        if codex is None:
            raise WorkflowError("Codex is not initialized")
        # `photoshop_required` is the full Builder contract (preflight plus
        # validate_psd on the candidate). `photoshop_preflight` checks only “Photoshop availability”:
        # Concept nodes use it to draw through COM and return a
        # variant manifest instead of a single final .psd file.
        if bool(node.config.get("photoshop_required", False)) or bool(
            node.config.get("photoshop_preflight", False)
        ):
            try:
                PhotoshopAutomation(workspace).preflight()
            except PhotoshopAutomationError as exc:
                raise InterventionRequired(
                    {
                        "node_id": node.id,
                        "node_title": node.title,
                        "type": "photoshop_attention",
                        "reason": str(exc),
                        "question": (
                            "Photoshop is unavailable. Check the installation or "
                            f"resources, then retry the node “{node.title}”."
                        ),
                    }
                ) from exc
        artifact_before = self._required_artifact_state(node, workspace)

        self._stage(node, 2, "Building the prompt and attachments")
        context = dict(context)
        user_requirements = self._active_user_requirements(node)
        context["user_requirements"] = user_requirements
        task_transition = self._active_task_transition(node)
        context["previous_task_transition"] = task_transition
        reference_receipt = self._reference_analysis_for_node(node, workspace)
        if reference_receipt:
            context["reference_analysis_receipt"] = {
                key: reference_receipt[key]
                for key in ("analysis_path", "file_count", "library_sha256")
            }
        if node.kind == "prompt_reviewer":
            if bool(node.config.get("compact_flow_context", True)):
                downstream_ids = self._reachable_from([node.id])
                context["flow_chain"] = "\n".join(
                    f"- {item.kind} [{item.short_id}]: {item.title}; "
                    f"output={item.config.get('output_format', 'control')}"
                    for item in self.workflow.nodes
                    if item.id in downstream_ids and item.id != node.id
                ) or "No downstream nodes"
            else:
                context["flow_chain"] = self.workflow.describe_chain(node.id)
            if not str(context.get("entry_prompt", "")).strip():
                managed_input = next(
                    (
                        value
                        for key in ("task", "input", "data")
                        if isinstance((value := inputs.get(key)), dict)
                        and str(value.get("prompt", "")).strip()
                    ),
                    None,
                )
                context["entry_prompt"] = (
                    str(managed_input["prompt"])
                    if managed_input is not None
                    else stringify(inputs)
                    if inputs
                    else ""
                )
        elif (
            node.kind == "task_reviewer"
            and not str(context.get("criteria", "")).strip()
        ):
            context["criteria"] = self._resolve_criteria(node)

        attachments = self._collect_attachments(node, inputs, workspace)
        attachments.extend(extra_attachments or [])

        task_id = self._active_task_id_for(node)
        qa_packet_payload: dict[str, Any] = {}
        packet_path: Path | None = None
        if node.kind == "task_reviewer" and bool(
            node.config.get("deterministic_qa_enabled", False)
        ):
            qa_files = self._existing_input_files(inputs, workspace)
            qa_packet_payload = qa_packet(
                workspace,
                qa_files,
                task_id=task_id,
                attempt_id=(
                    f"attempt-{self.checkpoint.iterations.get(node.id, 0) + 1:03d}"
                ),
                validator_version=str(
                    node.config.get("deterministic_validator_version", "1")
                ),
            )
            packet_cache = JsonArtifactCache(workspace, "qa-packets")
            packet_path = packet_cache.save(
                f"{node.id}-{qa_packet_payload['packet_hash']}", qa_packet_payload
            )
            attachments.append(packet_path)
            context["qa_packet"] = {
                "path": str(packet_path),
                "packet_hash": qa_packet_payload["packet_hash"],
                "file_count": len(qa_packet_payload["files"]),
                "missing_files": list(qa_packet_payload["missing_files"]),
            }

        # Any node can have a huge list of files. Give the agent a count
        # and a sample instead of thousands of paths.
        # Compact only the prompt representation. Edges still carry
        # the complete data.
        if bool(node.config.get("compact_review_inputs", True)):
            compact_inputs = self._compact_review_inputs(
                inputs,
                file_sample_limit=max(
                    0, int(node.config.get("review_file_sample_limit", 20))
                ),
            )
            context["inputs"] = compact_inputs
            for key in inputs:
                if key in context:
                    context[key] = compact_inputs.get(key)

        additional_workspaces = self._resolved_agent_folders(node, workspace)
        prompt = self._compose_agent_prompt(
            node, context, workspace, additional_workspaces, attachments
        )
        instructions = self._compose_agent_instructions(node, workspace)
        instruction_sections = [instructions]
        if node.kind == "task_reviewer":
            instruction_sections.append(
                "# FlowAI rules for validating QA responses\n"
                + task_review_contract_rules(
                    max(0, min(100, int(node.config.get("pass_threshold", 80))))
                )
            )
        if task_transition and node.kind in {
            "prompt_reviewer",
            "executor",
            "task_reviewer",
        }:
            instruction_sections.append(
                self._task_transition_block(task_transition)
            )
        if user_requirements:
            instruction_sections.append(
                self._user_requirements_block(user_requirements)
            )
        if reference_receipt:
            compact_receipt = {
                key: reference_receipt[key]
                for key in ("analysis_path", "file_count", "library_sha256")
            }
            instruction_sections.append(
                "# Verified UI reference cache\n"
                f"All {reference_receipt['file_count']} references have already been "
                "analyzed once. Library SHA-256: "
                f"{reference_receipt['library_sha256']}. Do not repeat the "
                "analysis of the entire folder or reread every source image. "
                "Use the saved analysis_path as your style reference, following "
                "the pinned modern-ui skill. Open original "
                "references only for specific comparisons. "
                "Treat the source directory as read-only. The analysis text "
                "is intentionally omitted from each turn's context.\n\n"
                "reference_analysis_receipt:\n"
                + json.dumps(compact_receipt, ensure_ascii=False, indent=2)
            )
        retry_contract = self._retry_context_from(inputs)
        if (
            retry_contract
            and not retry_contract.get("retry_contract_hash")
            and node.kind == "executor"
            and bool(node.config.get("legacy_retry_upgrade_enabled", False))
            and isinstance(retry_contract.get("previous_review"), dict)
        ):
            legacy_review = normalize_task_review(
                retry_contract["previous_review"],
                pass_threshold=80,
                strict=False,
            )
            upgraded = build_retry_contract(
                legacy_review,
                workspace=workspace,
                task_id=task_id or "flow",
                source_qa_run_id=str(legacy_review.get("qa_run_id") or "legacy"),
            )
            upgraded.update(
                {
                    "reason": str(retry_contract.get("reason") or ""),
                    "must_fix": [
                        str(issue.get("must_fix") or issue.get("description") or "")
                        for issue in upgraded.get("issues", [])
                        if isinstance(issue, dict)
                    ],
                    "candidate_path": str(
                        retry_contract.get("candidate_path") or ""
                    ),
                    "user_requirements": retry_contract.get("user_requirements")
                    or [],
                    "previous_review": legacy_review,
                    "instruction": (
                        "Fix only artifact issues. The FlowAI engine owns "
                        "system_issues. Do not edit progress/status manually."
                    ),
                    "upgraded_from_legacy_retry": True,
                }
            )
            configured_checks = [
                str(item)
                for item in node.config.get("legacy_retry_protected_checks", [])
                if str(item)
            ]
            configured_files: list[str] = []
            configured_hashes: dict[str, str] = {}
            for raw_path in node.config.get("legacy_retry_protected_files", []):
                try:
                    protected_path = self._resolved_file(str(raw_path), workspace)
                    protected_path.relative_to(workspace.resolve())
                except (OSError, RuntimeError, ValueError):
                    continue
                if not protected_path.is_file():
                    continue
                protected_text = str(protected_path)
                configured_files.append(protected_text)
                configured_hashes[protected_text] = runtime_file_sha256(
                    protected_path
                )
            upgraded["protected_passed_checks"] = list(
                dict.fromkeys(
                    [
                        *upgraded.get("protected_passed_checks", []),
                        *configured_checks,
                    ]
                )
            )
            upgraded["immutable_files"] = list(
                dict.fromkeys(
                    [*upgraded.get("immutable_files", []), *configured_files]
                )
            )
            upgraded["immutable_hashes"].update(configured_hashes)
            upgraded["retry_contract_hash"] = quality_payload_hash(upgraded)
            task_slug = "".join(
                character if character.isalnum() or character in "-_" else "-"
                for character in (task_id or "flow")
            ).strip("-") or "flow"
            contract_path = atomic_write_json(
                workspace
                / ".flowai"
                / "runtime"
                / "retry-contracts"
                / task_slug
                / "recovered-legacy-retry.json",
                upgraded,
            )
            upgraded["contract_path"] = str(contract_path)
            self.checkpoint.retry_contracts[
                f"legacy:{task_id or 'flow'}"
            ] = dict(upgraded)
            retry_contract = upgraded
            self._emit(
                "retry_contract_upgraded",
                node=node,
                message=(
                    "Converted previous QA feedback into a machine-readable retry contract. "
                    "Removed engine_state items from the Executor's work"
                ),
                task_id=task_id or "flow",
                contract_path=str(contract_path),
                failed_checks=list(upgraded.get("failed_checks") or []),
                system_issue_count=len(upgraded.get("system_issues") or []),
            )
        if retry_contract and retry_contract.get("retry_contract_hash"):
            regressions = protected_artifact_regressions(retry_contract, workspace)
            if regressions:
                raise InterventionRequired(
                    {
                        "node_id": node.id,
                        "node_title": node.title,
                        "type": "protected_artifact_regression",
                        "task_id": task_id,
                        "regressions": regressions,
                        "question": (
                            "A protected artifact that passed QA has changed. "
                            "Flow stopped before restarting the Executor."
                        ),
                    }
                )
            instruction_sections.append(
                "# Machine-readable retry contract\n"
                "Work only on failed_checks within editable_files/regions. "
                "Preserve protected_passed_checks and immutable_files. Before "
                "an expensive iterative operation, specify the target check, output and metric. "
                "Stop when the acceptance threshold is reached or when there "
                "is no meaningful improvement. Save the best candidate regularly.\n\n"
                + json.dumps(retry_contract, ensure_ascii=False, indent=2)
            )
        operation_policy = node.config.get("operation_policy")
        if node.kind == "executor" and isinstance(operation_policy, dict):
            instruction_sections.append(
                "# Iterative operation policy\n"
                "There is no hard time limit. Each local search must "
                "follow this operation budget and support early stopping, "
                "no-improvement patience, cancellation and versioned checkpoints of the best result:\n"
                + json.dumps(operation_policy, ensure_ascii=False, indent=2)
            )
        operation_intent_path: Path | None = None
        if (
            node.kind == "executor"
            and retry_contract.get("retry_contract_hash")
            and bool(node.config.get("operation_intent_required", False))
        ):
            task_slug = "".join(
                character if character.isalnum() or character in "-_" else "-"
                for character in (task_id or "flow")
            ).strip("-") or "flow"
            operation_intent_path = (
                workspace
                / ".flowai"
                / "runtime"
                / "operation-intents"
                / node.id
                / f"{task_slug}-{retry_contract['retry_contract_hash'][:16]}.json"
            )
            operation_intent_path.parent.mkdir(parents=True, exist_ok=True)
            instruction_sections.append(
                "# Required operation intent\n"
                "Before running a Python script for iterative search, create "
                "this JSON with a file tool. Do not use a shell to create it. "
                "The engine will validate it before starting the expensive command:\n"
                f"{operation_intent_path}\n\n"
                "Fields: target_check (only from failed_checks), input_files, "
                "output_files, metric, acceptable_threshold, max_operations, "
                "no_improvement_patience, checkpoint_every and "
                "retry_contract_hash. The output cannot be immutable."
            )
        instructions = "\n\n".join(instruction_sections)
        input_character_limit = max(
            1,
            int(
                node.config.get(
                    "input_character_limit", AGENT_INPUT_CHARACTER_LIMIT
                )
            ),
        )
        input_character_count = len(prompt) + len(instructions)
        if input_character_count > input_character_limit:
            raise WorkflowError(
                f"Input for node “{node.title}” contains {input_character_count} characters. "
                f"The limit is {input_character_limit}. Shorten source_path or the template, or "
                "enable compact_review_inputs before retrying."
            )
        # Warn about growing inputs before the transport rejects them,
        # while there is still room to reduce the context.
        if input_character_count > input_character_limit * CONTEXT_BUDGET_WARNING_RATIO:
            self._emit(
                "context_budget_warning",
                node=node,
                message=(
                    f"Node input uses {input_character_count} of "
                    f"{input_character_limit} characters. Context is growing."
                ),
                task_id=task_id,
                input_characters=input_character_count,
                prompt_characters=len(prompt),
                instruction_characters=len(instructions),
                input_character_limit=input_character_limit,
            )

        memory = str(node.config.get("memory", "thread"))
        thread_scope = self._thread_scope(node, task_id)
        resume_id = (
            self.checkpoint.thread_ids.get(thread_scope, "")
            if memory in {"thread", "task_thread"}
            else ""
        )
        delivered = (
            dict(self.checkpoint.thread_inputs.get(resume_id, {}))
            if resume_id
            else {}
        )

        cache: JsonArtifactCache | None = None
        if node.kind == "prompt_reviewer" and bool(node.config.get("prompt_cache_enabled", False)):
            cache = JsonArtifactCache(workspace, "prompt-cache")
        elif node.kind == "task_reviewer" and bool(node.config.get("qa_cache_enabled", False)):
            cache = JsonArtifactCache(workspace, "qa-cache")

        attachment_fingerprints: list[dict[str, Any]] = []
        fingerprint_inputs = []
        if cache is not None or node.kind == "task_reviewer":
            fingerprint_inputs = [item for item in attachments if item != packet_path]
            for skill in node.config.get("skills", []):
                if isinstance(skill, dict) and skill.get("path"):
                    path = Path(str(skill["path"])).expanduser()
                    if not path.is_absolute():
                        path = workspace / path
                    fingerprint_inputs.append(path / "SKILL.md" if path.is_dir() else path)
        # The QA packet contains volatile attempt/mtime fields. Its content
        # identity is already captured separately by packet_hash.
        for attachment in dict.fromkeys(fingerprint_inputs):
            try:
                stat = attachment.stat()
                attachment_fingerprints.append(
                    {
                        "path": str(attachment),
                        "size": stat.st_size,
                        "sha256": runtime_file_sha256(attachment),
                    }
                )
            except OSError:
                attachment_fingerprints.append(
                    {"path": str(attachment), "missing": True}
                )
        cache_identity = quality_payload_hash(
            {
                "node_id": node.id,
                "task_id": task_id,
                "prompt": prompt,
                "instructions": instructions,
                "model": node.config.get("model"),
                "reasoning_effort": node.config.get("reasoning_effort"),
                "skills": node.config.get("skills") or [],
                "sandbox": node.config.get("sandbox"),
                "strict": node.config.get("strict_review_contract"),
                "attachments": attachment_fingerprints,
                "qa_packet_hash": qa_packet_payload.get("packet_hash", ""),
                # Text-only agent outputs need a new judgment on retry. Do not
                # reuse a verdict across attempts without identical file evidence.
                "text_attempt": (
                    self.checkpoint.iterations.get(node.id, 0)
                    if node.kind == "task_reviewer" and not qa_packet_payload.get("files")
                    else None
                ),
                "schema": node.config.get("output_schema") or {},
            }
        )
        if cache is not None:
            cached = cache.load(f"{node.id}-{cache_identity}")
            if isinstance(cached, dict) and isinstance(cached.get("data"), dict):
                cached_data = dict(cached["data"])
                cached_data.pop("usage", None)
                if node.kind == "task_reviewer":
                    try:
                        cached_data = normalize_task_review(
                            cached_data,
                            pass_threshold=max(
                                0, min(100, int(node.config.get("pass_threshold", 80)))
                            ),
                            strict=bool(
                                node.config.get("strict_review_contract", True)
                            ),
                        )
                    except QAContractError:
                        cached_data = {}
                if cached_data:
                    if node.kind == "prompt_reviewer":
                        self.checkpoint.prompt_cache_keys[node.id] = cache_identity
                    elif node.kind == "task_reviewer":
                        self.checkpoint.qa_cache_keys[node.id] = cache_identity
                    self._emit(
                        "agent_cache_hit",
                        node=node,
                        message=(
                            "Reused verified QA results for unchanged files"
                            if node.kind == "task_reviewer"
                            else "Reused the prepared prompt for an unchanged task"
                        ),
                        cache_key=cache_identity,
                    )
                    if node.kind == "task_reviewer":
                        artifact_hash = str(
                            qa_packet_payload.get("packet_hash") or cache_identity
                        )
                        cached_data.update(
                            {
                                "task_id": task_id or "flow",
                                "evaluated_artifact_hash": artifact_hash,
                                "score_status": "current",
                            }
                        )
                        score_record = self._record_qa_score(
                            node,
                            cached_data,
                            task_id=task_id,
                            artifact_hash=artifact_hash,
                            cached=True,
                        )
                        cached_data.update(
                            {
                                "qa_run_id": score_record["qa_run_id"],
                                "attempt_id": score_record["attempt_id"],
                                "score_delta_explanation": score_record[
                                    "score_delta_explanation"
                                ],
                            }
                        )
                    return NodeResult(
                        node.id,
                        "success",
                        text=str(cached.get("text") or ""),
                        data=cached_data,
                    )

        sandbox = str(node.config.get("sandbox", "read-only"))
        audit_before = snapshot_workspace(
            workspace,
            hash_all=sandbox == "read-only" and bool(
                node.config.get("read_only_audit", True)
            ),
            ignore_runtime=True,
        )

        self._stage(node, 3, "Connecting to the model")
        self._emit(
            "agent_prompt",
            node=node,
            message="Assembled prompt",
            prompt=prompt,
            instructions=instructions,
            workspace=str(workspace),
            additional_workspaces=[str(path) for path in additional_workspaces],
            attachments=[str(path) for path in attachments],
            resumed=bool(resume_id),
            prompt_characters=len(prompt),
            instruction_characters=len(instructions),
            input_characters=input_character_count,
            input_character_limit=input_character_limit,
        )

        self._stage(node, 4, "Agent working")

        validated_operation_intent: dict[str, Any] = {}

        def report(activity: dict[str, Any]) -> None:
            nonlocal validated_operation_intent
            summary = str(activity.get("summary", "")).strip()
            if not summary:
                return
            detail = (
                dict(activity.get("detail") or {})
                if isinstance(activity.get("detail"), dict)
                else {}
            )
            command = str(detail.get("command") or summary).strip()
            command_folded = command.casefold()
            kind_folded = str(activity.get("kind") or "").casefold()
            iterative_command = (
                str(activity.get("phase") or "") == "started"
                and (
                    "command" in kind_folded
                    or "execution" in kind_folded
                    or "tool" in kind_folded
                )
                and (
                    ("python" in command_folded and ".py" in command_folded)
                    or any(
                        marker in command_folded
                        for marker in ("optimize", "optimizer", "iteration-fit")
                    )
                )
            )
            if iterative_command and operation_intent_path is not None:
                try:
                    raw_intent = json.loads(
                        operation_intent_path.read_text(encoding="utf-8")
                    )
                    validated_operation_intent = validate_operation_intent(
                        raw_intent,
                        contract=retry_contract,
                        workspace=workspace,
                        policy=(
                            operation_policy
                            if isinstance(operation_policy, dict)
                            else None
                        ),
                    )
                except (OSError, ValueError, OperationIntentError) as exc:
                    codex.cancel_active()
                    errors = (
                        list(exc.errors)
                        if isinstance(exc, OperationIntentError)
                        else [str(exc)]
                    )
                    raise InterventionRequired(
                        {
                            "node_id": node.id,
                            "node_title": node.title,
                            "type": "operation_intent_rejected",
                            "task_id": task_id,
                            "command": command,
                            "intent_path": str(operation_intent_path),
                            "errors": errors,
                            "question": (
                                "Blocked the iterative command before execution. Its "
                                "target was not confirmed by the active retry contract."
                            ),
                        }
                    ) from exc
                atomic_write_json(operation_intent_path, validated_operation_intent)
                self.checkpoint.active_operation.update(
                    {
                        "operation": command,
                        "operation_intent": validated_operation_intent,
                        "operation_intent_path": str(operation_intent_path),
                    }
                )
                self._emit(
                    "operation_started",
                    node=node,
                    message=(
                        "Started a verified operation for "
                        f"{validated_operation_intent['target_check']}"
                    ),
                    task_id=task_id,
                    operation=command,
                    operation_intent=validated_operation_intent,
                )

            progress = operation_progress_from_activity(
                {"summary": summary, "detail": detail}
            )
            if progress:
                self.checkpoint.active_operation.update(progress)
                self.checkpoint.active_operation["last_progress_at"] = (
                    datetime.now(timezone.utc).isoformat()
                )
                self._emit(
                    "operation_progress",
                    node=node,
                    message=(
                        f"Iteration {progress['iteration']}"
                        + (
                            f"/{progress['max_iterations']}"
                            if progress.get("max_iterations")
                            else ""
                        )
                        + (
                            f" · best {progress['best_metric']}"
                            if progress.get("best_metric")
                            else ""
                        )
                    ),
                    task_id=task_id,
                    operation_intent=validated_operation_intent,
                    **progress,
                )
                self._checkpoint_boundary("running")
            self._emit(
                "agent_activity",
                node=node,
                message=summary,
                kind=str(activity.get("kind", "")),
                phase=str(activity.get("phase", "")),
                paths=[str(item) for item in activity.get("paths", [])],
                detail=detail,
            )

        run = codex.run_agent(
            prompt=prompt,
            developer_instructions=instructions,
            model=str(node.config.get("model", "gpt-5.6-terra")),
            sandbox=sandbox,
            workspace=workspace,
            additional_workspaces=additional_workspaces,
            reasoning_effort=str(node.config.get("reasoning_effort", "medium")),
            attachments=attachments,
            skills=[
                {
                    "name": str(item.get("name", "")),
                    "path": str(item.get("path", "")),
                }
                for item in node.config.get("skills", [])
                if isinstance(item, dict)
            ],
            resume_thread_id=resume_id,
            delivered_inputs=delivered,
            on_activity=report,
        )
        if self._stop.is_set():
            raise RunCancelled("Flow stopped")
        self._stage(node, 5, "Processing the agent response")
        self._last_steps = run.items
        self.checkpoint.protocol_steps[node.id] = list(run.items)
        for step in run.items:
            kind = str(step.get("kind", "step"))
            summary = str(step.get("summary", "")).strip()
            if summary:
                self._emit(
                    "agent_step",
                    node=node,
                    message=f"{kind}: {summary}",
                )
        self._last_resumed = bool(resume_id)
        if run.thread_id and memory in {"thread", "task_thread"}:
            self.checkpoint.thread_ids[thread_scope] = run.thread_id
            self.checkpoint.thread_inputs[run.thread_id] = dict(run.delivered_inputs)
            # Forget the contents of a thread once no node owns it.
            live = set(self.checkpoint.thread_ids.values())
            self.checkpoint.thread_inputs = {
                key: value
                for key, value in self.checkpoint.thread_inputs.items()
                if key in live
            }

        input_tokens = 0
        if isinstance(run.usage, dict):
            for key in ("input_tokens", "inputTokens"):
                try:
                    input_tokens = int(run.usage.get(key, 0) or 0)
                except (TypeError, ValueError):
                    input_tokens = 0
                if input_tokens:
                    break
        soft_limit = max(1, int(node.config.get("context_soft_limit", 80_000)))
        if (
            input_tokens > soft_limit
            and memory in {"thread", "task_thread"}
            and run.thread_id
        ):
            self.checkpoint.thread_ids.pop(thread_scope, None)
            self.checkpoint.thread_inputs.pop(run.thread_id, None)
            self._emit(
                "context_compacted",
                node=node,
                message=(
                    f"Context of {input_tokens} tokens exceeded the soft limit "
                    f"{soft_limit}. The next turn will start in a fresh task thread"
                ),
                task_id=task_id,
                input_tokens=input_tokens,
                soft_limit=soft_limit,
            )

        # Text nodes forward evidence via `data.response`. Parsing
        # their responses as JSON would let a fragment such as
        # `{"element_id": "E19"}` inside a report replace the entire
        # response, leaving the next node without the evidence.
        parsed = extract_json(run.text) if self._expects_json(node) else None
        text = run.text
        if node.kind == "task_reviewer":
            if not isinstance(parsed, dict) or "verdict" not in parsed:
                contract_error = QAContractError(
                    ["QA must return JSON with a verdict field"], parsed or run.text[:500]
                )
            else:
                try:
                    parsed = normalize_task_review(
                        parsed,
                        pass_threshold=max(
                            0, min(100, int(node.config.get("pass_threshold", 80)))
                        ),
                        strict=bool(node.config.get("strict_review_contract", True)),
                    )
                    contract_error = None
                except QAContractError as exc:
                    contract_error = exc

            correction_limit = max(
                0, int(node.config.get("qa_correction_attempts", 1))
            )
            correction_attempt = 0
            while contract_error is not None and correction_attempt < correction_limit:
                correction_attempt += 1
                self._emit(
                    "qa_contract_correction",
                    node=node,
                    message="Contradictory QA response. Repairing only the JSON contract.",
                    errors=list(contract_error.errors),
                    attempt=correction_attempt,
                )
                correction_prompt = (
                    "Fix only the structure and internal consistency of your "
                    "previous QA response. Do not reread files or change the "
                    "assessment unless logically necessary. Return JSON only. Rules: "
                    + task_review_contract_rules(
                        max(0, min(100, int(node.config.get("pass_threshold", 80))))
                    )
                    + "\n\nContract errors:\n- "
                    + "\n- ".join(contract_error.errors)
                    + "\n\nPrevious response:\n"
                    + run.text
                )
                correction = codex.run_agent(
                    prompt=correction_prompt,
                    developer_instructions=instructions,
                    model=str(node.config.get("model", "gpt-5.6-terra")),
                    sandbox=sandbox,
                    workspace=workspace,
                    additional_workspaces=additional_workspaces,
                    reasoning_effort=str(
                        node.config.get("reasoning_effort", "medium")
                    ),
                    attachments=[],
                    skills=[],
                    resume_thread_id=run.thread_id,
                    delivered_inputs=run.delivered_inputs,
                    on_activity=report,
                )
                run.items.extend(correction.items)
                run.text = correction.text
                run.thread_id = correction.thread_id or run.thread_id
                run.delivered_inputs = dict(correction.delivered_inputs)
                if correction.usage:
                    run.usage = dict(correction.usage)
                    run.context_window = correction.context_window
                parsed = extract_json(correction.text)
                try:
                    parsed = normalize_task_review(
                        parsed,
                        pass_threshold=max(
                            0, min(100, int(node.config.get("pass_threshold", 80)))
                        ),
                        strict=bool(node.config.get("strict_review_contract", True)),
                    )
                    contract_error = None
                    text = correction.text
                except QAContractError as exc:
                    contract_error = exc
            if contract_error is not None:
                raise InterventionRequired(
                    {
                        "node_id": node.id,
                        "node_title": node.title,
                        "type": "invalid_qa_contract",
                        "errors": list(contract_error.errors),
                        "invalid_response": run.text[:4000],
                        "question": (
                            "QA returned an invalid or contradictory response "
                            f"after {correction_attempt + 1} attempts. "
                            "Flow paused to prevent an invalid assessment from reaching the next node."
                        ),
                    }
                )
            data: Any = parsed
        elif parsed is not None:
            data = parsed
        else:
            data = {"response": run.text}

        self._last_steps = run.items
        self.checkpoint.protocol_steps[node.id] = list(run.items)

        ledger = diff_workspace(
            workspace, audit_before, hash_changed=True, ignore_runtime=True
        )
        mutations = [
            {"kind": kind, **entry}
            for kind in ("generated", "modified", "deleted")
            for entry in ledger[kind]
        ]
        if sandbox == "read-only" and mutations:
            report_path = write_audit_report(
                workspace,
                node_id=node.id,
                mutation={
                    "node_id": node.id,
                    "node_title": node.title,
                    "sandbox": sandbox,
                    "mutations": mutations,
                },
            )
            raise InterventionRequired(
                {
                    "node_id": node.id,
                    "node_title": node.title,
                    "type": "read_only_mutation",
                    "mutations": mutations,
                    "audit_path": str(report_path),
                    "question": (
                        "A read-only node changed files. Flow stopped. The changes "
                        "were rejected and are listed in the audit report."
                    ),
                }
            )

        if bool(node.config.get("variant_contract_enabled", False)):
            incoming_contract = inputs.get("prompt")
            retry_contract = (
                dict(incoming_contract)
                if isinstance(incoming_contract, dict)
                else self._retry_context_from(inputs)
            )
            try:
                data = verify_variant_manifest(
                    data,
                    workspace,
                    previous=self.checkpoint.variant_manifests.get(node.id),
                    retry_context=retry_contract,
                )
            except (TypeError, ValueError) as exc:
                raise WorkflowError(
                    f"Concept contract violated by node “{node.title}”: {exc}"
                ) from exc
            self.checkpoint.variant_manifests[node.id] = dict(data)

        if bool(node.config.get("enforce_project_outputs", False)):
            try:
                declared_outputs = validate_declared_output_paths(data, workspace)
            except ValueError as exc:
                raise WorkflowError(
                    f"Node “{node.title}” exceeded the project boundary: {exc}"
                ) from exc
            if isinstance(data, dict) and declared_outputs:
                data = dict(data)
                data["_declared_output_files"] = declared_outputs

        data = self._verify_required_artifact(
            node, data, workspace, before_state=artifact_before
        )

        generated_files = [entry["path"] for entry in ledger["generated"]]
        modified_files = [entry["path"] for entry in ledger["modified"]]
        if mutations or node.id in self.checkpoint.file_ledgers:
            self._record_file_ledger(node.id, mutations)
        if mutations and node.kind == "executor":
            self._mark_qa_score_pending(node, task_id)
        if isinstance(data, dict) and (generated_files or modified_files):
            data = dict(data)
            data["_generated_files"] = generated_files
            data["_modified_files"] = modified_files
            # Keep the full ledger in the checkpoint for auditing. No consumer
            # reads it from `data`, where it would be copied into prompts,
            # events and run logs. This once inflated a prompt to 3.38 million
            # characters. File consumers use `_generated_files`.

        if retry_contract and retry_contract.get("retry_contract_hash"):
            regressions = protected_artifact_regressions(retry_contract, workspace)
            if regressions:
                raise InterventionRequired(
                    {
                        "node_id": node.id,
                        "node_title": node.title,
                        "type": "protected_artifact_regression",
                        "task_id": task_id,
                        "regressions": regressions,
                        "question": (
                            "The Executor changed an artifact that had already passed QA. "
                            "Full Visual QA was skipped. Fix the regression."
                        ),
                    }
                )

        if run.usage and isinstance(data, dict):
            data = dict(data)
            data["usage"] = {**run.usage, "context_window": run.context_window}

        if node.kind == "prompt_reviewer" and isinstance(data, dict):
            improved = data.get("improved_prompt")
            if isinstance(improved, str) and improved.strip():
                text = improved

        if node.kind == "task_reviewer" and isinstance(data, dict):
            data = dict(data)
            artifact_hash = str(
                qa_packet_payload.get("packet_hash")
                or data.get("approved_artifact_hash")
                or cache_identity
            )
            data.update(
                {
                    "task_id": task_id or "flow",
                    "evaluated_artifact_hash": artifact_hash,
                    "score_status": "current",
                }
            )
            score_record = self._record_qa_score(
                node,
                data,
                task_id=task_id,
                artifact_hash=artifact_hash,
            )
            data.update(
                {
                    "qa_run_id": score_record["qa_run_id"],
                    "attempt_id": score_record["attempt_id"],
                    "score_delta_explanation": score_record[
                        "score_delta_explanation"
                    ],
                }
            )

        if cache is not None and isinstance(data, dict):
            cache.save(
                f"{node.id}-{cache_identity}",
                {"node_id": node.id, "text": text, "data": data},
            )
            if node.kind == "prompt_reviewer":
                self.checkpoint.prompt_cache_keys[node.id] = cache_identity
            elif node.kind == "task_reviewer":
                self.checkpoint.qa_cache_keys[node.id] = cache_identity

        return NodeResult(node.id, "success", text=text, data=data)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _resolved_file(raw_path: str, workspace: Path) -> Path:
        path = Path(raw_path).expanduser()
        if not path.is_absolute():
            path = workspace / path
        return path.resolve()

    def _required_artifact_state(
        self, node: FlowNode, workspace: Path
    ) -> tuple[int, int, int] | None:
        required_raw = str(node.config.get("required_output_path", "")).strip()
        if not required_raw:
            return None
        required = local_output_path(required_raw, workspace, ARTIFACTS_DIR)
        if not required.is_file():
            return None
        stat = required.stat()
        return stat.st_mtime_ns, stat.st_size, stat.st_ino

    def _verify_required_artifact(
        self,
        node: FlowNode,
        data: Any,
        workspace: Path,
        *,
        before_state: tuple[int, int, int] | None = None,
    ) -> Any:
        """Verify and fingerprint an agent artifact before downstream dispatch.

        A configured ``required_output_path`` turns the reported path into a strict
        handoff contract: the exact file must exist when the node completes. This
        prevents a reviewer from accidentally checking an older or renamed file.
        """
        required_raw = str(node.config.get("required_output_path", "")).strip()
        protected_raw = str(node.config.get("protected_source_path", "")).strip()
        photoshop_required = bool(node.config.get("photoshop_required", False))
        if not required_raw and not protected_raw and not photoshop_required:
            return data
        if not isinstance(data, dict):
            raise WorkflowError(
                f"Node “{node.title}” must return JSON describing the artifact"
            )

        enriched = dict(data)
        protected: Path | None = None
        if protected_raw:
            protected = self._resolved_file(protected_raw, workspace)
            if not protected.is_file():
                raise WorkflowError(f"Protected source file is missing: {protected}")
            expected_hash = str(node.config.get("protected_source_sha256", "")).strip()
            if expected_hash:
                actual_hash = runtime_file_sha256(protected)
                if actual_hash.casefold() != expected_hash.casefold():
                    raise WorkflowError(
                        f"Node “{node.title}” modified a protected original: {protected}"
                    )

        if not required_raw and not photoshop_required:
            return enriched

        if required_raw:
            required = local_output_path(required_raw, workspace, ARTIFACTS_DIR)
        else:
            reported_raw = str(
                enriched.get("candidate_path") or enriched.get("output_path") or ""
            ).strip()
            if not reported_raw:
                raise WorkflowError(
                    f"Node “{node.title}” must return candidate_path for the PSD it created"
                )
            try:
                required = workspace_child(workspace, reported_raw)
            except ValueError as exc:
                raise WorkflowError(str(exc)) from exc
            if required.suffix.casefold() != ".psd":
                raise WorkflowError(
                    f"Node “{node.title}” must return a real .psd file: {required}"
                )
        if protected is not None and required == protected:
            raise WorkflowError("The output artifact cannot overwrite the original")
        reported_raw = str(
            enriched.get("candidate_path") or enriched.get("output_path") or ""
        ).strip()
        if reported_raw:
            reported = local_output_path(reported_raw, workspace, ARTIFACTS_DIR)
            if reported != required:
                raise WorkflowError(
                    f"Node “{node.title}” reported an incorrect artifact path: "
                    f"{reported}. Expected: {required}"
                )
        if not required.is_file():
            raise WorkflowError(
                f"Node “{node.title}” did not create the required artifact: {required}"
            )

        try:
            stat = required.stat()
            artifact_hash = runtime_file_sha256(required)
        except OSError as exc:
            raise WorkflowError(
                f"Could not record the artifact “{required}”: {exc}"
            ) from exc
        current_state = stat.st_mtime_ns, stat.st_size, stat.st_ino
        if before_state is not None and current_state == before_state:
            raise WorkflowError(
                f"Node “{node.title}” did not update the artifact on this pass: {required}"
            )
        enriched["candidate_path"] = str(required)
        enriched["output_path"] = str(required)
        enriched["artifact"] = {
            "path": str(required),
            "size_bytes": stat.st_size,
            "mtime_ns": stat.st_mtime_ns,
            "sha256": artifact_hash,
        }
        if photoshop_required:
            try:
                validation = PhotoshopAutomation(workspace).validate_psd(required)
            except PhotoshopAutomationError as exc:
                raise InterventionRequired(
                    {
                        "node_id": node.id,
                        "node_title": node.title,
                        "type": "photoshop_attention",
                        "reason": str(exc),
                        "candidate_path": str(required),
                        "question": (
                            "Photoshop could not reopen the PSD. "
                            "Check the file and rerun PSD Builder."
                        ),
                    }
                ) from exc
            enriched["photoshop_validation"] = validation
            self.checkpoint.photoshop_reports[node.id] = dict(validation)
        return enriched

    @staticmethod
    def _verdict_from(inputs: dict[str, Any]) -> bool:
        def parse(value: Any) -> bool:
            if isinstance(value, bool):
                return value
            if isinstance(value, str) and value.strip().casefold() in {"true", "false"}:
                return value.strip().casefold() == "true"
            raise WorkflowError("Result expects an unambiguous true or false verdict")

        if "verdict" in inputs:
            return parse(inputs["verdict"])
        for key in ("review", "task_review", "verdict_data"):
            candidate = resolve_path(inputs, f"{key}.verdict", default=None)
            if candidate is not None:
                return parse(candidate)
        for value in inputs.values():
            if isinstance(value, dict) and "verdict" in value:
                return parse(value["verdict"])
        raise WorkflowError(
            "Result did not receive a verdict. Connect it to "
            "Task Reviewer (data → review or data.verdict → verdict)."
        )

    @staticmethod
    def _review_payload_from(inputs: dict[str, Any]) -> dict[str, Any]:
        for key in ("review", "task_review", "verdict_data"):
            candidate = inputs.get(key)
            if isinstance(candidate, dict) and "verdict" in candidate:
                return dict(candidate)
        for value in inputs.values():
            if isinstance(value, dict) and "verdict" in value:
                return dict(value)
        return {}

    @staticmethod
    def _retry_context_from(value: Any) -> dict[str, Any]:
        if isinstance(value, dict):
            retry_context = value.get("retry_context")
            if isinstance(retry_context, dict):
                return dict(retry_context)
            for nested in value.values():
                found = WorkflowRunner._retry_context_from(nested)
                if found:
                    return found
        elif isinstance(value, list):
            for nested in value:
                found = WorkflowRunner._retry_context_from(nested)
                if found:
                    return found
        return {}

    def _candidate_path_from(self, inputs: dict[str, Any]) -> str:
        def inspect(value: Any) -> str:
            if not isinstance(value, dict):
                return ""
            for key in ("candidate_path", "output_path"):
                candidate = value.get(key)
                if isinstance(candidate, str) and candidate.strip():
                    return candidate.strip()
            artifact = value.get("artifact")
            if isinstance(artifact, dict):
                candidate = artifact.get("path")
                if isinstance(candidate, str) and candidate.strip():
                    return candidate.strip()
            for nested in value.values():
                candidate = inspect(nested)
                if candidate:
                    return candidate
            return ""

        candidate = inspect(inputs)
        if candidate:
            return candidate
        for result in reversed(list(self.outputs.values())):
            candidate = inspect(result.data)
            if candidate:
                return candidate
        return ""

    @staticmethod
    def _reason_from(inputs: dict[str, Any]) -> str:
        for key in ("reason", "review", "task_review"):
            if key == "reason" and isinstance(inputs.get(key), str):
                return str(inputs[key])
            candidate = resolve_path(inputs, f"{key}.reason", default=None)
            if isinstance(candidate, str) and candidate.strip():
                return candidate
        for value in inputs.values():
            if isinstance(value, dict) and isinstance(value.get("reason"), str):
                return str(value["reason"])
        return ""

    def _nearest_upstream(
        self, node_id: str, kinds: tuple[str, ...]
    ) -> FlowNode | None:
        seen: set[str] = set()
        frontier = [edge.source for edge in self._graph.incoming(node_id)]
        found: dict[str, FlowNode] = {}
        while frontier:
            following: list[str] = []
            for current in frontier:
                if current in seen:
                    continue
                seen.add(current)
                node = self._graph.find(current)
                if node is None:
                    continue
                found.setdefault(node.kind, node)
                following.extend(
                    edge.source for edge in self._graph.incoming(current)
                )
            for kind in kinds:
                if kind in found:
                    return found[kind]
            frontier = following
        for kind in kinds:
            if kind in found:
                return found[kind]
        return None

    def _resolve_criteria(self, node: FlowNode) -> str:
        reference = str(node.config.get("criteria_node", "")).strip()
        target = (
            self._graph.find(reference)
            if reference
            else self._nearest_upstream(node.id, ("prompt_reviewer", "entry"))
        )
        if target is None:
            return ""
        result = self.outputs.get(target.id)
        if result is None:
            return str(target.config.get("text", ""))
        if isinstance(result.data, dict):
            improved = result.data.get("improved_prompt")
            if isinstance(improved, str) and improved.strip():
                return improved
        return result.text

    def _collect_attachments(
        self, node: FlowNode, inputs: dict[str, Any], workspace: Path
    ) -> list[Path]:
        raw: list[str] = [
            str(item) for item in node.config.get("attachments", []) if str(item)
        ]
        incoming = inputs.get("attachments")
        if isinstance(incoming, str):
            raw.append(incoming)
        elif isinstance(incoming, list):
            raw.extend(str(item) for item in incoming if str(item))
        raw.extend(self._active_managed_task_attachments(node))

        resolved: list[Path] = []
        for item in raw:
            path = Path(item).expanduser()
            if not path.is_absolute():
                path = workspace / path
            if path not in resolved:
                resolved.append(path)
        return resolved

    def _active_managed_task_attachments(self, target: FlowNode) -> list[str]:
        attachments: list[str] = []
        for manager in self._graph.nodes_of_kind("tasks_manager"):
            if not self._is_forward_upstream(manager.id, target.id):
                continue
            progress = self.checkpoint.task_progress.get(manager.id, {})
            active_id = str(progress.get("active_task_id", ""))
            task = next(
                (
                    item
                    for item in self._managed_tasks_for_node(manager)
                    if str(item["id"]) == active_id
                ),
                None,
            )
            if task is None:
                continue
            for path in task.get("attachments", []):
                value = str(path)
                if value and value not in attachments:
                    attachments.append(value)
        return attachments

    def _active_task_id_for(self, target: FlowNode) -> str:
        if not self.checkpoint.task_progress:
            return ""
        for manager in self._graph.nodes_of_kind("tasks_manager"):
            task_id = str(
                self.checkpoint.task_progress.get(manager.id, {}).get(
                    "active_task_id", ""
                )
            )
            if task_id and self._is_forward_upstream(manager.id, target.id):
                return task_id
        return ""

    def _record_qa_score(
        self,
        node: FlowNode,
        review: dict[str, Any],
        *,
        task_id: str,
        artifact_hash: str,
        cached: bool = False,
    ) -> dict[str, Any]:
        scope = task_id or "flow"
        issue_ids = [
            str(item.get("defect_id") or "")
            for item in review.get("issues", [])
            if isinstance(item, dict) and str(item.get("defect_id") or "")
        ]
        history = self.checkpoint.qa_scores.setdefault(scope, [])
        previous = history[-1] if history else None
        previous_ids = {
            str(item)
            for item in (previous or {}).get("issue_ids", [])
            if str(item)
        }
        current_ids = set(issue_ids)
        seen_earlier = {
            str(item)
            for old in history[:-1]
            for item in old.get("issue_ids", [])
            if isinstance(old, dict) and str(item)
        }
        explanation = {
            "kind": "same_task_retry" if previous else "first_score_for_task",
            "previous_score": (
                int(previous.get("score", 0)) if isinstance(previous, dict) else None
            ),
            "score_delta": (
                int(review.get("score", 0) or 0)
                - int(previous.get("score", 0) or 0)
                if isinstance(previous, dict)
                else None
            ),
            "fixed_defect_ids": sorted(previous_ids - current_ids),
            "new_defect_ids": sorted(current_ids - previous_ids),
            "regressed_defect_ids": sorted(
                (current_ids - previous_ids) & seen_earlier
            ),
            "unchanged_defect_ids": sorted(current_ids & previous_ids),
        }
        record = {
            "task_id": scope,
            "reviewer_node_id": node.id,
            "qa_run_id": f"{node.id}:{self.checkpoint.iterations.get(node.id, 0) + 1}",
            "attempt_id": f"attempt-{self.checkpoint.iterations.get(node.id, 0) + 1:03d}",
            "score": int(review.get("score", 0) or 0),
            "verdict": bool(review.get("verdict", False)),
            "evaluated_artifact_hash": artifact_hash,
            "status": "current",
            "cached": bool(cached),
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
            "issue_ids": issue_ids,
            "score_delta_explanation": explanation,
        }
        if not history or any(
            history[-1].get(key) != record.get(key)
            for key in ("score", "verdict", "evaluated_artifact_hash", "status", "reviewer_node_id")
        ):
            history.append(record)
        self._emit(
            "qa_score_recorded",
            node=node,
            message=(
                f"QA for task {scope}: {record['score']}/100"
                + (" (cached)" if cached else "")
            ),
            **record,
        )
        return record

    def _mark_qa_score_pending(self, node: FlowNode, task_id: str) -> None:
        task_id = task_id or "flow"
        changed = False
        for record in self.checkpoint.qa_scores.get(task_id, []):
            if record.get("status") == "current":
                record["status"] = "stale"
                changed = True
        if changed:
            self._emit(
                "qa_score_pending",
                node=node,
                message=f"Task {task_id}: the artifact changed and needs another QA pass",
                task_id=task_id,
                score_status="pending",
            )

    def _is_forward_upstream(self, source_id: str, target_id: str) -> bool:
        seen: set[str] = set()
        stack = [edge.target for edge in self._graph.outgoing(source_id)]
        while stack:
            current = stack.pop()
            if current == target_id:
                return True
            if current in seen:
                continue
            seen.add(current)
            current_node = self._graph.find(current)
            if current_node is not None and current_node.kind == "result":
                continue
            stack.extend(edge.target for edge in self._graph.outgoing(current))
        return False

    def _compose_agent_prompt(
        self,
        node: FlowNode,
        context: dict[str, Any],
        workspace: Path | None = None,
        additional_workspaces: list[Path] | None = None,
        attachments: list[Path] | None = None,
    ) -> str:
        inputs = context.get("inputs", {})
        if not isinstance(inputs, dict):
            inputs = {}
        if node.config.get("prompt_source") == "input":
            incoming_prompt = inputs.get("prompt")
            if incoming_prompt is None:
                managed = next(
                    (
                        value
                        for value in inputs.values()
                        if isinstance(value, dict)
                        and str(value.get("prompt", "")).strip()
                    ),
                    None,
                )
                if managed is not None:
                    incoming_prompt = managed.get("prompt")
            if incoming_prompt is None:
                retry = self._retry_context_from(inputs)
                if retry:
                    incoming_prompt = retry
            if incoming_prompt is None:
                raise WorkflowError(
                    f"Node “{node.title}” expects the input variable “prompt”. "
                    "Map the previous node's text to prompt."
                )
            prompt = (
                incoming_prompt.strip()
                if isinstance(incoming_prompt, str)
                else stringify(
                    incoming_prompt, limit=PROMPT_VALUE_CHARACTER_LIMIT
                ).strip()
            )
            if isinstance(incoming_prompt, dict):
                prompt = (
                    "This is a structured retry contract. First follow binding "
                    "user decisions, then address all compatible items in "
                    "must_fix and preserve the accepted parts.\n\n"
                    + prompt
                )
            if not prompt:
                raise WorkflowError(f"Node “{node.title}” received an empty prompt")
            visible_inputs = {
                key: value
                for key, value in inputs.items()
                if key not in {"prompt", "attachments", "user_note"}
            }
        else:
            template = str(node.config.get("prompt", ""))
            prompt = render_template(
                template, context, value_limit=PROMPT_VALUE_CHARACTER_LIMIT
            ).strip()
            # Do not repeat values already inserted via {{…}} in the
            # “# Input data” section. With a large input, this used
            # to double the prompt size.
            substituted = self._template_variables(template)
            visible_inputs = {
                key: value
                for key, value in inputs.items()
                if key not in {"attachments", "user_note"} and key not in substituted
            }

        output_format = str(node.config.get("output_format", "text"))
        schema = node.config.get("output_schema") or {}

        sections = ["# Task\n" + prompt]
        requirements = self._normalized_requirements(
            context.get("user_requirements", [])
        )
        user_note = str(inputs.get("user_note", "")).strip()
        if user_note and user_note not in requirements:
            requirements.append(user_note)
        if requirements:
            sections.append(self._user_requirements_block(requirements))
        if visible_inputs:
            sections.append(
                "# Input data\n"
                + stringify(visible_inputs, limit=PROMPT_VALUE_CHARACTER_LIMIT)
            )
        if workspace is not None:
            folder_lines = [f"- Project (only writable folder): {workspace}"]
            folder_lines.extend(
                f"- Source (read-only): {path}"
                for path in additional_workspaces or []
            )
            sections.append("# Available working directories\n" + "\n".join(folder_lines))
            required_raw = str(node.config.get("required_output_path", "")).strip()
            if required_raw:
                required = local_output_path(
                    required_raw, workspace, ARTIFACTS_DIR
                )
                sections.append(
                    "# Required output artifact\n"
                    f"- Only permitted final path: {required}\n"
                    "- Do not use alternative names such as final_.png.\n"
                    "- Write the result to a temporary file in this directory, "
                    "validate it, then replace the final file atomically.\n"
                    "- The step will be rejected if the file is missing after your response."
                )
            protected_raw = str(node.config.get("protected_source_path", "")).strip()
            if protected_raw:
                protected = self._resolved_file(protected_raw, workspace)
                sections.append(
                    "# Protected original\n"
                    f"Do not edit or overwrite {protected}. "
                    "FlowAI will verify its SHA-256 after execution."
                )
        if attachments:
            sections.append(
                "# Attached local files\n"
                + "\n".join(f"- {item}" for item in attachments)
            )
        if output_format == "json" or schema:
            sections.append(
                "# Response format\n"
                "Return only valid JSON without a Markdown fence. Schema or example:\n"
                + json.dumps(
                    schema or {"result": "string"}, ensure_ascii=False, indent=2
                )
            )
        return "\n\n".join(sections)

    def _reference_analysis_for_node(
        self, node: FlowNode, workspace: Path
    ) -> dict[str, Any]:
        raw = node.config.get("reference_cache")
        if not isinstance(raw, dict) or not raw:
            return {}
        key = payload_sha256(raw)
        cached = self._reference_analysis_receipts.get(key)
        if cached is not None:
            return cached
        try:
            receipt = validate_reference_analysis_cache(raw, workspace)
        except ReferenceAnalysisCacheError as exc:
            raise InterventionRequired(
                {
                    "node_id": node.id,
                    "node_title": node.title,
                    "type": "reference_analysis_attention",
                    "reason": str(exc),
                    "source_dir": str(raw.get("source_dir") or ""),
                    "analysis_path": str(raw.get("analysis_path") or ""),
                    "question": (
                        "The UI reference analysis cache is missing or out of date. "
                        "Flow paused for attention. Perform one "
                        "controlled reanalysis of the library and update the "
                        "manifest before resuming."
                    ),
                }
            ) from exc
        self._reference_analysis_receipts[key] = receipt
        self._emit(
            "reference_analysis_cache_hit",
            node=node,
            message=(
                f"Reused the analysis of {receipt['file_count']} UI references"
            ),
            source_dir=receipt["source_dir"],
            analysis_path=receipt["analysis_path"],
            library_sha256=receipt["library_sha256"],
        )
        return receipt

    def _resolved_agent_folders(self, node: FlowNode, workspace: Path) -> list[Path]:
        candidates = self.workflow.resolved_additional_folders(self.project_path)
        raw_node_paths = [
            str(item) for item in node.config.get("additional_folders", []) if str(item)
        ]
        legacy_workspace = str(node.config.get("workspace", "")).strip()
        if legacy_workspace:
            raw_node_paths.insert(0, legacy_workspace)
        for raw_path in raw_node_paths:
            path = Path(raw_path).expanduser()
            if not path.is_absolute():
                path = workspace / path
            path = path.resolve()
            if path != workspace and path not in candidates:
                candidates.append(path)
        for path in candidates:
            if not path.is_dir():
                raise WorkflowError(f"Additional working directory does not exist: {path}")
        return candidates

    @staticmethod
    def _compose_agent_instructions(node: FlowNode, workspace: Path) -> str:
        sections: list[str] = [
            (
                "# Flow file placement rules\n"
                f"Flow project directory: {workspace}. Create all new files, directories, "
                "scripts, temporary materials, reports and final artifacts "
                "inside this directory. Additional working directories and absolute "
                "paths outside the project are read-only sources. Do not modify them or "
                "create anything there. If an older task requests an external "
                "output path, save the equivalent under this project's artifacts directory "
                "and return the actual local path. Store utility scripts "
                "under tools and results under artifacts."
            )
        ]
        written = str(node.config.get("instructions", "")).strip()
        if written:
            sections.append(written)
        # Codex opens pinned skills automatically. Adding the same SKILL.md
        # to the instruction files would insert a second copy of the
        # same text into the context on every turn.
        pinned: set[Path] = set()
        for skill in node.config.get("skills", []):
            raw = str(skill.get("path", "")).strip() if isinstance(skill, dict) else ""
            if raw:
                pinned.add(Path(raw).expanduser().resolve())
        for raw_path in node.config.get("instruction_files", []):
            path = Path(str(raw_path)).expanduser()
            if not path.is_absolute():
                path = workspace / path
            path = path.resolve()
            if path.suffix.casefold() not in {".md", ".markdown"}:
                raise WorkflowError(f"The instructions file must be Markdown: {path}")
            if not path.is_file():
                raise WorkflowError(f"Persistent instructions file not found: {path}")
            if path in pinned:
                continue
            try:
                content = path.read_text(encoding="utf-8-sig").strip()
            except (OSError, UnicodeError) as exc:
                raise WorkflowError(
                    f"Could not read instructions file {path}: {exc}"
                ) from exc
            if content:
                sections.append(f"# Instructions from {path.name}\n{content}")
        return "\n\n".join(sections)

    # ------------------------------------------------------------------
    # Work Reviewer
    # ------------------------------------------------------------------

    def _protocol_directory(self) -> Path:
        if self.run_directory is not None:
            return self.run_directory
        base = self.project_path.parent if self.project_path else Path.cwd()
        stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f")
        return base / "runs" / stamp

    def _start_protocol(self, reviewer: FlowNode) -> None:
        if self.checkpoint.protocol_path:
            path = Path(self.checkpoint.protocol_path)
        else:
            path = self._protocol_directory() / PROTOCOL_NAME
            self.checkpoint.protocol_path = str(path)
        self.protocol = WorkReviewProtocol(path, self.workflow.name)
        monitored = WorkReviewProtocol.monitored_ids(self.workflow, reviewer)
        self.protocol.begin(
            self.workflow, monitored, records=self.checkpoint.protocol_records
        )

    def _record_protocol(
        self, node: FlowNode, result: NodeResult, iteration: int
    ) -> None:
        if self.protocol is None:
            return
        extra: dict[str, Any] = {}
        if node.kind == "result" and isinstance(result.data, dict):
            extra["Branch"] = str(result.data.get("branch", "")).upper()
            extra["Verdict"] = result.data.get("verdict")
            if result.data.get("reason"):
                extra["Reason"] = result.data["reason"]
        self.protocol.record(
            node=node,
            iteration=iteration,
            result_status=result.status,
            duration_seconds=result.duration_seconds,
            prompt=self._last_prompt if node.is_agent else "",
            instructions=self._last_instructions if node.is_agent else "",
            attachments=self._last_attachments if node.is_agent else [],
            steps=self._last_steps,
            text=result.text,
            error=result.error,
            thread_id=self.checkpoint.thread_ids.get(node.id, ""),
            resumed=self._last_resumed,
            extra=extra,
        )
        self.checkpoint.protocol_records = self.protocol.snapshot()

    def _run_work_reviewer(
        self,
        reviewer: FlowNode,
        workspace: Path,
        codex: CodexAdapter,
        status: str,
    ) -> None:
        if self.protocol is None:
            return
        protocol_path = self.protocol.path
        context = {
            "inputs": {},
            "workflow": {"name": self.workflow.name},
            "protocol_path": str(protocol_path),
            "run_status": status,
        }
        self._emit(
            "work_review_started",
            node=reviewer,
            message="Work Reviewer is analyzing the activity log",
        )
        self._stage(reviewer, 1, "Preparing the activity log")
        started = time.perf_counter()
        started_at = datetime.now(timezone.utc).isoformat()
        try:
            result = self._execute_agent(
                reviewer,
                {},
                context,
                workspace,
                codex,
                extra_attachments=[protocol_path],
            )
        except RunCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - an analysis failure must not interrupt the whole run
            self._emit(
                "work_review_failed",
                node=reviewer,
                message=f"Could not analyze the activity log: {exc}",
            )
            return

        result.started_at = started_at
        result.finished_at = datetime.now(timezone.utc).isoformat()
        result.duration_seconds = round(time.perf_counter() - started, 3)
        iteration = self.checkpoint.iterations.get(reviewer.id, 0) + 1
        self._store(reviewer, result, iteration=iteration)

        self._stage(reviewer, 6, "Saving the Work Reviewer report")
        report_path = str(reviewer.config.get("report_path", "")).strip()
        target = (
            local_output_path(report_path, workspace, REPORTS_DIR)
            if report_path
            else protocol_path.with_name(REPORT_NAME)
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(result.text, encoding="utf-8")
        self._emit(
            "work_review_finished",
            node=reviewer,
            result=result,
            message=f"Work analysis saved to {target}",
            report_path=str(target),
            protocol_path=str(protocol_path),
        )

    def _emit(
        self,
        event_type: str,
        *,
        node: FlowNode | None = None,
        result: NodeResult | None = None,
        **payload: Any,
    ) -> None:
        self.checkpoint.event_cursor += 1
        if event_type == "agent_prompt":
            self._last_prompt = str(payload.get("prompt", ""))
            self._last_instructions = str(payload.get("instructions", ""))
            self._last_attachments = list(payload.get("attachments", []))
        LOGGER.info(
            "Engine event workflow=%r type=%s node=%s",
            self.workflow.name,
            event_type,
            node.id if node is not None else "-",
        )
        callback = self.on_event
        if callback is None:
            return
        event: dict[str, Any] = {
            "type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_cursor": self.checkpoint.event_cursor,
            **payload,
        }
        if node:
            event["node_id"] = node.id
            event["node_title"] = node.title
        if result:
            event["result"] = result.to_dict()
        callback(event)
