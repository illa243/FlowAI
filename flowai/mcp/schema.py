from __future__ import annotations

from typing import Any

from ..models import AGENT_KINDS, NODE_COLORS, NODE_LABELS, FlowNode, Workflow

DESCRIPTIONS: dict[str, str] = {
    "entry": "User input and attachments. This node starts the route.",
    "tasks_manager": (
        "Queue of sequential tasks. NEXT emits the active task. "
        "DONE fires when no tasks remain. Connect the "
        "TRUE output of Result back to this node."
    ),
    "prompt_reviewer": "Agent that clarifies the prompt before execution.",
    "executor": "Agent that completes the task and creates files.",
    "task_reviewer": (
        "QA agent. Returns consistent JSON with verdict and score. "
        "TRUE requires a score of at least pass_threshold, an empty must_fix, "
        "no blocking issues and no failed checks. If JSON repairs fail, "
        "the Flow waits for an invalid_qa_contract user decision."
    ),
    "result": (
        "Branch on the review outcome. TRUE accepts the work. FALSE requests revision. "
        "EXHAUSTED (yellow) indicates that the active task ran out of attempts "
        "and must be marked as failed."
    ),
    "work_reviewer": (
        "Analyzes the activity log. It has no ports and stays outside the route."
    ),
    "calibrator": (
        "Analyzes an unsuccessful attempt after the Kth FALSE and suggests edits "
        "for selected nodes. Route: Result.FALSE → Calibration Stop → Executor. "
        "The out port forwards retry_context. auto_skip bypasses analysis."
    ),
}

CONFIG_HINTS: dict[str, dict[str, str]] = {
    "calibrator": {
        "false_threshold": (
            "Number of FALSE results before pausing the Flow to show "
            "recommendations. Defaults to 2."
        ),
        "skills": (
            "Skills pinned to the node, listed as {name, path}. Codex "
            "loads them before the agent's first step."
        ),
        "thread_source": (
            "ID of the Task Reviewer node whose Codex thread the analysis resumes. "
            "The engine fills this in automatically."
        ),
    }
}


def _config_fields(kind: str) -> dict[str, Any]:
    node = FlowNode.create(kind)
    return {
        name: {"type": type(value).__name__, "default": value}
        for name, value in node.config.items()
    }


def describe_kind(kind: str) -> dict[str, Any]:
    if kind not in NODE_LABELS:
        raise ValueError(f"Unknown node type: {kind}")
    node = FlowNode.create(kind)
    workflow = Workflow(nodes=[node])
    return {
        "kind": kind,
        "label": NODE_LABELS[kind],
        "color": NODE_COLORS[kind],
        "is_agent": kind in AGENT_KINDS,
        "ports": list(workflow.ports_of(node.id)),
        "description": DESCRIPTIONS[kind],
        "config_fields": _config_fields(kind),
        "config": CONFIG_HINTS.get(kind, {}),
    }


def node_kinds() -> list[dict[str, Any]]:
    return [describe_kind(kind) for kind in NODE_LABELS]
