from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

from .calibration import CALIBRATION_SCHEMA

FLOW_FORMAT_VERSION = 2
DEFAULT_NODE_WIDTH = 220.0
DEFAULT_NODE_HEIGHT = 130.0


class UnsupportedFlowFormat(ValueError):
    """The current model cannot represent this project file."""


NODE_LABELS = {
    "entry": "Entry prompt",
    "tasks_manager": "Tasks Manager",
    "prompt_reviewer": "Prompt Reviewer",
    "executor": "Task Executor",
    "task_reviewer": "Task Reviewer",
    "result": "Result",
    "calibrator": "Calibration Stop",
    "work_reviewer": "Work Reviewer",
}


NODE_COLORS = {
    "entry": "#3B82F6",
    "tasks_manager": "#2563EB",
    "prompt_reviewer": "#0891B2",
    "executor": "#7C3AED",
    "task_reviewer": "#D97706",
    "result": "#16A34A",
    "calibrator": "#E11D48",
    "work_reviewer": "#DB2777",
}


# Nodes that start their own Codex thread.
AGENT_KINDS = frozenset(
    {
        "prompt_reviewer",
        "executor",
        "task_reviewer",
        "work_reviewer",
        "calibrator",
    }
)

# Nodes without ports stay outside the route.
SIDECAR_KINDS = frozenset({"work_reviewer"})

# Nodes with inputs and no outputs end the route.
TERMINAL_KINDS: frozenset[str] = frozenset()

# These nodes never start a Flow on their own.
NEVER_SEEDED = frozenset({"calibrator"})

RESULT_PORTS = ("true", "false", "exhausted")
TASK_MANAGER_PORTS = ("next", "done")
DEFAULT_PORT = "out"


PROMPT_REVIEW_SCHEMA: dict[str, Any] = {
    "improved_prompt": "string",
    "notes": ["string"],
}

TASK_REVIEW_SCHEMA: dict[str, Any] = {
    "verdict": True,
    "score": 100,
    "pass_threshold": 80,
    "reason": "string",
    "issues": [
        {
            "defect_id": "stable-id",
            "category": "visual_preference|visual_mismatch|technical_blocker|missing_requirement",
            "severity": "info|warning|blocking",
            "description": "string",
            "target_files": ["string"],
            "target_regions": [{"id": "string", "x": 0, "y": 0, "w": 0, "h": 0}],
            "rule_id": "stable-machine-rule",
            "must_fix": "string",
        }
    ],
    "must_fix": ["string"],
    "evidence_files": ["string"],
    "checks": [
        {
            "check_id": "stable-check-id",
            "status": "pass|fail",
            "target_files": ["string"],
            "evidence_files": ["string"],
        }
    ],
    "system_error": None,
}


def _agent_defaults(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "model": "gpt-5.6-terra",
        "reasoning_effort": "medium",
        "instructions": "",
        "instruction_files": [],
        "prompt": "",
        "prompt_source": "template",
        "sandbox": "workspace-write",
        "workspace": "",
        "additional_folders": [],
        "output_format": "text",
        "output_schema": {},
        "attachments": [],
        "skills": [],
        # The removed timeout_seconds field had no effect on the engine.
        # The user decides when to stop long-running work. Do not offer
        # a timer setting that would have no effect.
        "retries": 0,
        "memory": "thread",
        "context_soft_limit": 80_000,
        "prompt_cache_enabled": False,
        "qa_cache_enabled": False,
        "deterministic_qa_enabled": False,
        "read_only_audit": True,
    }
    base.update(overrides)
    return base


def new_managed_task(prompt: str = "") -> dict[str, Any]:
    return {
        "id": uuid4().hex,
        "prompt": str(prompt),
        "attachments": [],
    }


def normalize_managed_tasks(raw: Any) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    seen: set[str] = set()
    source = raw if isinstance(raw, list) else []
    for item in source:
        if not isinstance(item, dict):
            continue
        task_id = str(item.get("id") or uuid4().hex)
        while task_id in seen:
            task_id = uuid4().hex
        seen.add(task_id)
        task = dict(item)
        task.update(
            {
                "id": task_id,
                "title": str(item.get("title", "")),
                "prompt": str(item.get("prompt", "")),
                "screen": str(item.get("screen", "")),
                "states": [
                    str(state)
                    for state in item.get("states", [])
                    if str(state)
                ],
                "acceptance_criteria": [
                    str(rule)
                    for rule in item.get("acceptance_criteria", [])
                    if str(rule)
                ],
                "attachments": [
                    str(path) for path in item.get("attachments", []) if str(path)
                ],
                "export_profile": str(
                    item.get("export_profile") or "baseline"
                ),
            }
        )
        tasks.append(task)
    return tasks or [new_managed_task()]


def managed_task_title(task: dict[str, Any], index: int) -> str:
    configured = str(task.get("title") or "").strip()
    if configured:
        return configured[:54]
    first_line = next(
        (
            line.strip()
            for line in str(task.get("prompt", "")).splitlines()
            if line.strip()
        ),
        "",
    )
    return first_line[:54] or f"Task {index + 1}"


def task_states_from_progress(
    tasks: list[dict[str, Any]], progress: dict[str, Any]
) -> list[dict[str, Any]]:
    """Derive task display states from saved progress without mutating it.

    The runner computes the same states during execution. Use this
    function to restore the display from a checkpoint after restarting FlowAI.
    """
    failed = {str(item) for item in progress.get("failed_task_ids", [])}
    completed = {
        str(item)
        for item in progress.get("completed_task_ids", [])
        if str(item) not in failed
    }
    active_id = str(progress.get("active_task_id", ""))
    times = progress.get("times") or {}
    states: list[dict[str, Any]] = []
    for index, task in enumerate(tasks):
        task_id = str(task["id"])
        record = times.get(task_id) or {}
        states.append(
            {
                "id": task_id,
                "title": managed_task_title(task, index),
                "status": (
                    "failed"
                    if task_id in failed
                    else "completed"
                    if task_id in completed
                    else "running"
                    if task_id == active_id
                    else "pending"
                ),
                "seconds": round(float(record.get("seconds", 0.0) or 0.0), 3),
            }
        )
    return states


def _default_config(kind: str) -> dict[str, Any]:
    defaults: dict[str, dict[str, Any]] = {
        "entry": {
            "text": "Describe the task for the agent chain",
            "json": {},
            "attachments": [],
        },
        "tasks_manager": {
            "tasks": [new_managed_task()],
            "task_source": "static",
            "plan_save_path": "ui_project_spec.json",
        },
        "prompt_reviewer": _agent_defaults(
            instructions=(
                "Refine the initial prompt before another agent executes it. "
                "Consider the downstream nodes and make the prompt "
                "unambiguous, testable and sufficient for execution. If "
                "Flow supplies a trusted receipt for a previous Result TRUE, do not "
                "require an obsolete pre-confirmation marker as a prerequisite. "
                "Do not instruct the agent to edit progress. The engine owns "
                "state transitions."
            ),
            prompt=(
                "# User prompt\n{{entry_prompt}}\n\n"
                "# Decisions agreed with the user (GrillMe)\n{{grill_summary}}\n"
                "These are user decisions. Preserve them exactly. "
                "Clarify the prompt around them.\n\n"
                "# Downstream nodes\n{{flow_chain}}\n\n"
                "Return the improved prompt and a list of your changes."
            ),
            output_format="json",
            output_schema=dict(PROMPT_REVIEW_SCHEMA),
            sandbox="read-only",
            compact_flow_context=True,
            prompt_cache_enabled=True,
        ),
        "executor": _agent_defaults(
            instructions=(
                "Complete the entire task. If it comes back for revision, "
                "address the reviewer's specific findings and preserve the working parts. "
                "A trusted receipt for the previous Result TRUE is system evidence "
                "of a transition. Do not edit progress manually. FlowAI updates "
                "it atomically. Report an engine_state blocker if there is a conflict."
            ),
            prompt="{{prompt}}",
            prompt_source="input",
            # Generic/legacy executors keep one node thread. Flows with a
            # Tasks Manager opt into task_thread explicitly so tasks cannot
            # contaminate each other's context.
            memory="thread",
            operation_policy={
                "max_iterations": 500,
                "no_improvement_patience": 50,
                "min_delta": 0.0001,
                "checkpoint_every": 10,
            },
            operation_intent_required=False,
            legacy_retry_upgrade_enabled=False,
            legacy_retry_protected_checks=[],
            legacy_retry_protected_files=[],
        ),
        "task_reviewer": _agent_defaults(
            instructions=(
                "Check whether the work satisfies the task. "
                "Be specific. If you reject it, give concrete actions in must_fix "
                "and avoid general advice. A trusted receipt confirms only that "
                "the previous task finished. Do not reject the current result "
                "solely because of an old pre-confirmation marker if the receipt "
                "records a successful state patch. QA must never modify files."
            ),
            prompt=(
                "# Task to check against\n{{criteria}}\n\n"
                "# Executor output\n{{work}}\n\n"
                "Return a verdict using the response schema."
            ),
            output_format="json",
            output_schema=dict(TASK_REVIEW_SCHEMA),
            sandbox="read-only",
            criteria_node="",
            strict_review_contract=True,
            pass_threshold=80,
            qa_correction_attempts=1,
            qa_cache_enabled=True,
            deterministic_qa_enabled=True,
        ),
        "result": {
            "template": "{{work}}",
            "save_path": "",
            "true_limit": 1,
            "false_limit": 3,
            "task_attempt_limit": 2,
            "wait_for_confirmation": False,
            "confirmation_mode": "standard",
            "confirmation_ports": ["true", "false"],
            "final_task_result": True,
            "retry_guard_enabled": False,
            "retry_guard_threshold": 2,
            "regression_threshold": 1,
            "retry_contract_enabled": True,
            "transition_adapter": {},
            "learning_enabled": False,
        },
        "work_reviewer": _agent_defaults(
            instructions=(
                "Analyze the Flow activity log. For each node, assess "
                "efficiency, redundant steps, repetition, missing or excessive "
                "context and the reasons for rework."
            ),
            prompt=(
                "# Flow activity log\n"
                "Activity log attached as a file: {{protocol_path}}\n\n"
                "Analyze each node and give specific recommendations."
            ),
            sandbox="read-only",
            monitor_all=True,
            monitored_nodes=[],
            report_path="",
            review_triggers=["run_finished"],
            learning_log_path="learnings/ui_learnings.jsonl",
            project_profile_path="learnings/ui_project_profile.md",
            skill_proposals_path="learnings/skill-proposals",
        ),
        "calibrator": _agent_defaults(
            instructions=(
                "You just rejected the executor's work. Explain why it fell "
                "short of the expected quality and suggest specific edits. "
                "Distinguish the symptom from the cause. A rejection item describes "
                "a problem in the result. Use edits to change the underlying "
                "skill text or prompt. Put the EXACT current text in before "
                "or the edit cannot be applied. "
                "Leave each skill's scripts/ and assets/ directories unchanged."
                " First classify root_cause_category as artifact, "
                "agent_strategy, engine_state or tool_failure. For engine_state, "
                "do not obscure the defect with new prompt rules or propose edits. "
                "Return a system recommendation for Attention."
            ),
            prompt=(
                "# Skills the agent actually opened\n{{skills_used}}\n\n"
                "# Available skills\n{{skills_catalogue}}\n\n"
                "# Prompt for the failed task\n{{task_prompt}}\n\n"
                "# Executor node's persistent instructions\n"
                "{{node_instructions}}\n\n"
                "# Executor node prompt\n{{node_prompt}}\n\n"
                "# Files created by the executor\n{{generated_files}}\n\n"
                "Return JSON using the response schema."
            ),
            sandbox="read-only",
            output_format="json",
            output_schema=dict(CALIBRATION_SCHEMA),
            memory="thread",
            false_threshold=2,
            auto_skip=False,
            reviewed_nodes=[],
            thread_source="",
            reviewer_node="",
        ),
    }
    if kind not in defaults:
        raise UnsupportedFlowFormat(f"Unknown node type: {kind}")
    return dict(defaults[kind])


@dataclass(slots=True)
class FlowNode:
    id: str
    kind: str
    title: str
    x: float = 0.0
    y: float = 0.0
    config: dict[str, Any] = field(default_factory=dict)
    width: float = DEFAULT_NODE_WIDTH
    height: float = DEFAULT_NODE_HEIGHT

    @property
    def short_id(self) -> str:
        return self.id[:6]

    @property
    def is_agent(self) -> bool:
        return self.kind in AGENT_KINDS

    @classmethod
    def create(cls, kind: str, x: float = 0.0, y: float = 0.0) -> FlowNode:
        if kind not in NODE_LABELS:
            raise UnsupportedFlowFormat(f"Unknown node type: {kind}")
        return cls(
            id=uuid4().hex,
            kind=kind,
            title=NODE_LABELS[kind],
            x=x,
            y=y,
            config=_default_config(kind),
        )

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> FlowNode:
        kind = str(raw["kind"])
        if kind not in NODE_LABELS:
            raise UnsupportedFlowFormat(
                f"Node type “{kind}” is no longer supported. "
                "This Flow was created in format 1. Please recreate it."
            )
        supplied = dict(raw.get("config") or {})
        config = _default_config(kind)
        config.update(supplied)
        if kind == "task_reviewer":
            # Older Flows stored a short schema without issues/checks. Add
            # these fields while preserving custom names and extra user fields.
            schema = dict(TASK_REVIEW_SCHEMA)
            raw_schema = supplied.get("output_schema")
            if isinstance(raw_schema, dict):
                schema.update(raw_schema)
            config["output_schema"] = schema
            # New nodes enforce the contract immediately. Older nodes stay compatible
            # until the user or an explicit migration enables it.
            if "strict_review_contract" not in supplied:
                config["strict_review_contract"] = False
        # The engine never used this retired option. Remove it from old
        # Flows so users do not mistake it for a working setting.
        config.pop("timeout_seconds", None)
        if kind == "tasks_manager":
            config["tasks"] = normalize_managed_tasks(config.get("tasks"))
        return cls(
            id=str(raw["id"]),
            kind=kind,
            title=str(raw.get("title") or NODE_LABELS[kind]),
            x=float(raw.get("x", 0.0)),
            y=float(raw.get("y", 0.0)),
            width=float(raw.get("width", DEFAULT_NODE_WIDTH)),
            height=float(raw.get("height", DEFAULT_NODE_HEIGHT)),
            config=config,
        )


@dataclass(slots=True)
class FlowEdge:
    id: str
    source: str
    target: str
    source_port: str = DEFAULT_PORT
    source_path: str = "data"
    target_variable: str = "input"
    condition: str = ""
    transform: str = ""
    label: str = ""
    control_points: list[dict[str, float]] = field(default_factory=list)

    @classmethod
    def create(
        cls, source: str, target: str, source_port: str = DEFAULT_PORT
    ) -> FlowEdge:
        return cls(
            id=uuid4().hex, source=source, target=target, source_port=source_port
        )

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> FlowEdge:
        control_points: list[dict[str, float]] = []
        for point in raw.get("control_points", []):
            if not isinstance(point, dict) or "x" not in point or "y" not in point:
                continue
            try:
                x = float(point["x"])
                y = float(point["y"])
            except (TypeError, ValueError):
                continue
            control_points.append({"x": x, "y": y})
        return cls(
            id=str(raw["id"]),
            source=str(raw["source"]),
            target=str(raw["target"]),
            source_port=str(raw.get("source_port", DEFAULT_PORT)) or DEFAULT_PORT,
            source_path=str(raw.get("source_path", "data")),
            target_variable=str(raw.get("target_variable", "input")),
            condition=str(raw.get("condition", "")),
            transform=str(raw.get("transform", "")),
            label=str(raw.get("label", "")),
            control_points=control_points,
        )


class WorkflowIndex:
    """Lookup tables for a single validation or run, never cached on the editor."""

    __slots__ = ("_incoming", "_kinds", "_outgoing", "nodes", "topo_index")

    def __init__(self, workflow: Workflow) -> None:
        self.nodes: dict[str, FlowNode] = {}
        self.topo_index: dict[str, int] = {}
        self._incoming: dict[str, list[FlowEdge]] = {}
        self._outgoing: dict[str, list[FlowEdge]] = {}
        self._kinds: dict[str, list[FlowNode]] = {}
        for node in workflow.nodes:
            self.nodes.setdefault(node.id, node)
            self._kinds.setdefault(node.kind, []).append(node)
        for edge in workflow.edges:
            self._incoming.setdefault(edge.target, []).append(edge)
            self._outgoing.setdefault(edge.source, []).append(edge)

    def find(self, node_id: str) -> FlowNode | None:
        return self.nodes.get(node_id)

    def incoming(self, node_id: str) -> list[FlowEdge]:
        return self._incoming.get(node_id, [])

    def outgoing(self, node_id: str, port: str | None = None) -> list[FlowEdge]:
        edges = self._outgoing.get(node_id, [])
        if port is None or not edges:
            return edges
        return [edge for edge in edges if edge.source_port == port]

    def nodes_of_kind(self, kind: str) -> list[FlowNode]:
        return self._kinds.get(kind, [])

    def has_upstream_kind(self, node_id: str, kind: str) -> bool:
        seen: set[str] = set()
        stack = [edge.source for edge in self.incoming(node_id)]
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            node = self.find(current)
            if node is None:
                continue
            if node.kind == kind:
                return True
            stack.extend(edge.source for edge in self.incoming(current))
        return False


@dataclass(slots=True)
class Workflow:
    name: str = "New Flow"
    nodes: list[FlowNode] = field(default_factory=list)
    edges: list[FlowEdge] = field(default_factory=list)
    workspace: str = ""
    additional_folders: list[str] = field(default_factory=list)
    grill_summary: str = ""
    format_version: int = FLOW_FORMAT_VERSION

    def node(self, node_id: str) -> FlowNode:
        for node in self.nodes:
            if node.id == node_id:
                return node
        raise KeyError(node_id)

    def find(self, node_id: str) -> FlowNode | None:
        for node in self.nodes:
            if node.id == node_id:
                return node
        return None

    def incoming(self, node_id: str) -> list[FlowEdge]:
        return [edge for edge in self.edges if edge.target == node_id]

    def outgoing(self, node_id: str, port: str | None = None) -> list[FlowEdge]:
        return [
            edge
            for edge in self.edges
            if edge.source == node_id and (port is None or edge.source_port == port)
        ]

    def nodes_of_kind(self, kind: str) -> list[FlowNode]:
        return [node for node in self.nodes if node.kind == kind]

    def routed_nodes(self) -> list[FlowNode]:
        return [node for node in self.nodes if node.kind not in SIDECAR_KINDS]

    def remove_node(self, node_id: str) -> None:
        self.nodes = [node for node in self.nodes if node.id != node_id]
        self.edges = [
            edge
            for edge in self.edges
            if edge.source != node_id and edge.target != node_id
        ]

    def ports_of(self, node_id: str) -> tuple[str, ...]:
        return self._ports_for(self.find(node_id))

    @staticmethod
    def _ports_for(node: FlowNode | None) -> tuple[str, ...]:
        if node is None:
            return ()
        if node.kind in SIDECAR_KINDS:
            return ()
        if node.kind in TERMINAL_KINDS:
            return ()
        if node.kind == "result":
            return RESULT_PORTS
        if node.kind == "tasks_manager":
            return TASK_MANAGER_PORTS
        return (DEFAULT_PORT,)

    def result_port_limit(self, node: FlowNode, port: str) -> int:
        if node.kind == "result" and port == "exhausted":
            return 10**6
        configured = max(1, int(node.config.get(f"{port}_limit", 1)))
        if node.kind != "result" or port != "true":
            return configured
        managed_count = 0
        for edge in self.outgoing(node.id, "true"):
            target = self.find(edge.target)
            if target is None or target.kind != "tasks_manager":
                continue
            managed_count = max(
                managed_count,
                len(normalize_managed_tasks(target.config.get("tasks"))),
            )
        return max(configured, managed_count)

    def exhausted_target(self, node_id: str) -> FlowNode | None:
        """Tasks Manager connected to the yellow Result output, if any."""
        for edge in self.outgoing(node_id, "exhausted"):
            target = self.find(edge.target)
            if target is not None and target.kind == "tasks_manager":
                return target
        return None

    def calibrator_for(self, node_id: str) -> FlowNode | None:
        """Calibration node attached to the specified Result's FALSE output."""
        for edge in self.outgoing(node_id, "false"):
            target = self.find(edge.target)
            if target is not None and target.kind == "calibrator":
                return target
        return None

    def validate(self) -> list[str]:
        errors, _ = self.validate_and_index()
        return errors

    def validate_and_index(self) -> tuple[list[str], WorkflowIndex]:
        """Validate once and retain the traversal order for the runner."""
        graph = WorkflowIndex(self)
        errors: list[str] = []
        node_ids = graph.nodes.keys()
        if not self.nodes:
            errors.append("The Flow has no nodes")
        if len(node_ids) != len(self.nodes) or any(not key.strip() for key in node_ids):
            errors.append("Each node must have a unique, nonempty ID")
        edge_ids = {edge.id for edge in self.edges}
        if len(edge_ids) != len(self.edges) or any(not key.strip() for key in edge_ids):
            errors.append("Each edge must have a unique, nonempty ID")

        for edge in self.edges:
            if edge.source not in node_ids or edge.target not in node_ids:
                errors.append(f"Edge {edge.id} references a missing node")
                continue
            if edge.source == edge.target:
                errors.append("A node cannot connect to itself")
            if not edge.target_variable.strip():
                errors.append("Each edge requires an input variable")
            source = graph.nodes[edge.source]
            allowed = self._ports_for(source)
            if not allowed:
                errors.append(
                    f"Node “{source.title}” has no output ports "
                    "and cannot participate in the route"
                )
            elif edge.source_port not in allowed:
                errors.append(
                    f"Node “{source.title}” has no output “{edge.source_port}”"
                )
            target = graph.nodes[edge.target]
            if target.kind in SIDECAR_KINDS:
                errors.append(
                    f"Node “{target.title}” has no input ports "
                    "and cannot participate in the route"
                )

        for edge in self.edges:
            if edge.source_port != "exhausted":
                continue
            target = graph.find(edge.target)
            if target is None or target.kind != "tasks_manager":
                errors.append(
                    "EXHAUSTED can connect only to a Tasks Manager node"
                )

        for edge in self.edges:
            target = graph.find(edge.target)
            if target is None or target.kind != "calibrator":
                continue
            source = graph.find(edge.source)
            if (
                source is None
                or source.kind != "result"
                or edge.source_port != "false"
            ):
                errors.append(
                    f"Node “{target.title}” (Calibration Stop) can connect "
                    "only to the FALSE output of Result"
                )

        for edge in self.edges:
            source = graph.find(edge.source)
            if source is None or source.kind != "calibrator":
                continue
            target = graph.find(edge.target)
            if target is None or target.kind != "executor":
                errors.append(
                    f"The output of node “{source.title}” (Calibration Stop) can "
                    "connect only to an Executor node"
                )

        for node in graph.nodes_of_kind("result"):
            attached = [
                edge.target
                for edge in graph.outgoing(node.id, "false")
                if (found := graph.find(edge.target)) is not None
                and found.kind == "calibrator"
            ]
            if len(attached) > 1:
                errors.append(
                    f"Node “{node.title}” can have "
                    "only one Calibration Stop"
                )
            if attached and any(
                (target := graph.find(edge.target)) is not None
                and target.kind == "executor"
                for edge in graph.outgoing(node.id, "false")
            ):
                errors.append(
                    f"Node “{node.title}” must not lead directly to Executor "
                    "when FALSE connects to Calibration Stop. Use the "
                    "route Result.FALSE → Calibration Stop → Executor"
                )

        if len(graph.nodes_of_kind("work_reviewer")) > 1:
            errors.append("A Flow can contain only one Work Reviewer node")

        for node in graph.nodes_of_kind("tasks_manager"):
            tasks = normalize_managed_tasks(node.config.get("tasks"))
            if str(node.config.get("task_source") or "static") != "input_once":
                for index, task in enumerate(tasks):
                    if not str(task.get("prompt", "")).strip():
                        errors.append(
                            f"Task {index + 1} in node “{node.title}” has no prompt"
                        )
            if not graph.outgoing(node.id, "next"):
                errors.append(f"Node “{node.title}” needs a connection from its NEXT output")
            has_result_return = any(
                edge.source_port == "true"
                and (source := graph.find(edge.source)) is not None
                and source.kind == "result"
                for edge in graph.incoming(node.id)
            )
            if not has_result_return:
                errors.append(
                    f"Connect the TRUE output of Result back to node “{node.title}”"
                )

        for node in graph.nodes_of_kind("task_reviewer"):
            reference = str(node.config.get("criteria_node", "")).strip()
            if reference and reference not in node_ids:
                errors.append(
                    f"Node “{node.title}” references a deleted criteria node"
                )

        for node in graph.nodes_of_kind("result"):
            if not graph.has_upstream_kind(node.id, "task_reviewer"):
                errors.append(
                    f"A Task Reviewer must precede node “{node.title}” "
                    "to provide a verdict"
                )

        try:
            graph.topo_index = {
                node_id: index for index, node_id in enumerate(self.topological_order())
            }
        except ValueError as exc:
            errors.append(str(exc))
        return errors, graph

    def topological_order(self) -> list[str]:
        """Order nodes after removing back edges from Result.

        This graph must be acyclic. Every permitted cycle must pass
        through a Result node with branch counters.
        """
        nodes_by_id = {node.id: node for node in self.nodes}
        ids = list(nodes_by_id)
        indegree = {node_id: 0 for node_id in ids}
        adjacency: dict[str, list[str]] = {node_id: [] for node_id in ids}
        for edge in self.edges:
            if edge.source not in adjacency or edge.target not in indegree:
                continue
            if nodes_by_id[edge.source].kind == "result":
                continue
            adjacency[edge.source].append(edge.target)
            indegree[edge.target] += 1

        ready = [node_id for node_id in ids if indegree[node_id] == 0]
        # Calibration Stop is never seeded into the initial queue, but after a
        # Result.FALSE it must run before the retry branch.  Keeping it first in
        # the runtime topological order makes that guarantee independent of the
        # order in which nodes happen to be stored in the Flow JSON.
        # Stable sort preserves file order within each group.
        ready.sort(key=lambda node_id: nodes_by_id[node_id].kind != "calibrator")
        ordered: list[str] = []
        cursor = 0
        while cursor < len(ready):
            node_id = ready[cursor]
            cursor += 1
            ordered.append(node_id)
            for target in adjacency[node_id]:
                indegree[target] -= 1
                if indegree[target] == 0:
                    ready.append(target)
        if len(ordered) != len(ids):
            raise ValueError(
                "The Flow contains a cycle that bypasses Result. "
                "Back edges are allowed only from True/False outputs."
            )
        return ordered

    def describe_chain(self, from_node_id: str) -> str:
        """Describe the nodes that will run after the specified node."""
        graph = WorkflowIndex(self)
        order = {
            node_id: index for index, node_id in enumerate(self.topological_order())
        }
        seen: set[str] = set()
        stack = [edge.target for edge in graph.outgoing(from_node_id)]
        collected: list[FlowNode] = []
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            node = graph.find(current)
            if node is None:
                continue
            collected.append(node)
            stack.extend(edge.target for edge in graph.outgoing(current))
        collected.sort(key=lambda item: order.get(item.id, len(order)))

        lines: list[str] = []
        for node in collected:
            lines.append(f"- {node.short_id} · {NODE_LABELS[node.kind]} “{node.title}”")
            if node.kind == "result":
                lines.append(
                    f"  Pass limits: True={node.config.get('true_limit', 1)}, "
                    f"False={node.config.get('false_limit', 3)}"
                )
                continue
            prompt = str(node.config.get("prompt", "")).strip()
            if prompt:
                lines.append(f"  Node prompt: {prompt}")
        return "\n".join(lines) or "No downstream nodes"

    def to_dict(self) -> dict[str, Any]:
        return {
            "format_version": self.format_version,
            "name": self.name,
            "workspace": self.workspace,
            "additional_folders": list(self.additional_folders),
            "grill_summary": self.grill_summary,
            "nodes": [asdict(node) for node in self.nodes],
            "edges": [asdict(edge) for edge in self.edges],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Workflow:
        version = int(raw.get("format_version", 1))
        if version > FLOW_FORMAT_VERSION:
            raise UnsupportedFlowFormat(
                f"A newer version of FlowAI created this file (format {version}). "
                f"This version reads format {FLOW_FORMAT_VERSION}."
            )
        if version < FLOW_FORMAT_VERSION:
            raise UnsupportedFlowFormat(
                f"Flow format {version} is no longer supported. "
                "Version 0.3 replaced the node set. Please recreate the Flow."
            )
        return cls(
            name=str(raw.get("name") or "Flow"),
            workspace=str(raw.get("workspace") or ""),
            additional_folders=[
                str(item) for item in raw.get("additional_folders", []) if str(item)
            ],
            grill_summary=str(raw.get("grill_summary") or ""),
            format_version=version,
            nodes=[FlowNode.from_dict(item) for item in raw.get("nodes", [])],
            edges=[FlowEdge.from_dict(item) for item in raw.get("edges", [])],
        )

    def resolved_workspace(self, project_path: Path | None = None) -> Path:
        if project_path:
            return project_path.resolve().parent
        if self.workspace.strip():
            return Path(self.workspace).expanduser().resolve()
        return Path.cwd().resolve()

    def resolved_additional_folders(
        self, project_path: Path | None = None
    ) -> list[Path]:
        workspace = self.resolved_workspace(project_path)
        resolved: list[Path] = []
        raw_paths = list(self.additional_folders)
        # Since format v2 ``workspace`` may point at a legacy source directory.
        # For a saved Flow its own folder is always the write root, while this
        # legacy location remains available only as an additional source.
        if project_path is not None and self.workspace.strip():
            raw_paths.insert(0, self.workspace)
        for raw_path in raw_paths:
            path = Path(raw_path).expanduser()
            if not path.is_absolute():
                path = workspace / path
            path = path.resolve()
            if path != workspace and path not in resolved:
                resolved.append(path)
        return resolved
