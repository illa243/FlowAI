from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - for type hints only
    from .models import FlowNode, Workflow

PROTOCOL_NAME = "work-review.md"
REPORT_NAME = "work-review-report.md"

# Maximum text length for a single activity log entry.
TEXT_LIMIT = 6000


def _fence(text: str, language: str = "text") -> str:
    body = text.strip()
    if not body:
        return "_(empty)_"
    if len(body) > TEXT_LIMIT:
        body = body[:TEXT_LIMIT] + "\n… (truncated)"
    fence = "```"
    while fence in body:
        fence += "`"
    return f"{fence}{language}\n{body}\n{fence}"


class WorkReviewProtocol:
    """Activity log for Flow nodes maintained by the engine.

    Create the file before the first node starts. Append after each pass,
    then pass the file to Work Reviewer for analysis. The engine already
    has all this data and does not need to request it from agents.
    """

    def __init__(self, path: Path, workflow_name: str) -> None:
        self.path = path
        self.workflow_name = workflow_name
        self.started_at = datetime.now().astimezone()
        self.finished_at: datetime | None = None
        self.status = "running"
        self.failed_tasks: list[str] = []
        self._headers: dict[str, str] = {}
        self._sections: dict[str, list[str]] = {}
        self._order: list[str] = []

    @classmethod
    def monitored_ids(cls, workflow: Workflow, reviewer: FlowNode) -> list[str]:
        """Nodes covered by the log. By default, include all except the reviewer itself."""
        candidates = [node.id for node in workflow.nodes if node.id != reviewer.id]
        if bool(reviewer.config.get("monitor_all", True)):
            return candidates
        selected = {
            str(item) for item in reviewer.config.get("monitored_nodes", []) if item
        }
        return [node_id for node_id in candidates if node_id in selected]

    def begin(
        self,
        workflow: Workflow,
        monitored_ids: list[str],
        records: dict[str, list[str]] | None = None,
    ) -> Path:
        from .models import NODE_LABELS

        self._headers.clear()
        self._sections.clear()
        self._order = list(monitored_ids)
        for node_id in self._order:
            node = workflow.find(node_id)
            if node is None:
                continue
            self._headers[node_id] = (
                f"{node.short_id} · {NODE_LABELS[node.kind]} “{node.title}”"
            )
            self._sections[node_id] = list((records or {}).get(node_id, []))
        self._write()
        return self.path

    def record(
        self,
        *,
        node: FlowNode,
        iteration: int,
        result_status: str,
        duration_seconds: float,
        prompt: str = "",
        instructions: str = "",
        attachments: list[str] | None = None,
        steps: list[dict[str, Any]] | None = None,
        text: str = "",
        error: str = "",
        thread_id: str = "",
        resumed: bool = False,
        extra: dict[str, Any] | None = None,
    ) -> None:
        if node.id not in self._sections:
            return

        lines = [f"### Pass {iteration} · {result_status} · {duration_seconds} s"]
        if node.is_agent:
            lines.append(
                f"- Model: `{node.config.get('model', '')}` · "
                f"reasoning: `{node.config.get('reasoning_effort', '')}` · "
                f"access: `{node.config.get('sandbox', '')}`"
            )
        if thread_id:
            state = "resumed" if resumed else "new"
            lines.append(f"- Codex thread: `{thread_id}` ({state})")
        if attachments:
            lines.append(
                "- Attachments: " + ", ".join(f"`{item}`" for item in attachments)
            )
        for key, value in (extra or {}).items():
            lines.append(f"- {key}: {value}")

        if prompt:
            lines.append("\n**Prompt**\n" + _fence(prompt))
        if instructions:
            lines.append("\n**Persistent instructions**\n" + _fence(instructions))
        if steps:
            lines.append("\n**Agent steps**")
            for index, step in enumerate(steps, start=1):
                lines.append(
                    f"{index}. `{step.get('kind', '?')}` — {step.get('summary', '')}"
                )
        if text:
            lines.append("\n**Result**\n" + _fence(text))
        if error:
            lines.append("\n**Error**\n" + _fence(error))

        self._sections[node.id].append("\n".join(lines))
        self._write()

    def snapshot(self) -> dict[str, list[str]]:
        """Activity log entries to save in the run checkpoint."""
        return {node_id: list(items) for node_id, items in self._sections.items()}

    def finish(self, status: str, failed_tasks: list[str] | None = None) -> Path:
        self.status = status
        self.failed_tasks = list(failed_tasks or [])
        self.finished_at = datetime.now().astimezone()
        self._write()
        return self.path

    def _write(self) -> None:
        stamp = self.started_at.strftime("%Y-%m-%d %H:%M:%S")
        head = [
            f"# Flow activity log “{self.workflow_name}”",
            "",
            f"- Run: {stamp}",
            f"- Status: {self.status}",
        ]
        if self.finished_at is not None:
            head.append(
                f"- Finished: {self.finished_at.strftime('%Y-%m-%d %H:%M:%S')}"
            )
        head.extend(
            [
                "",
                "Each Flow node has a section below named after its short ID.",
                "FlowAI records the following automatically after each pass through a node:",
                "prompt, persistent instructions, attachment paths, actual agent steps",
                "and the result.",
                "",
                "## Monitored nodes",
                "",
            ]
        )
        for node_id in self._order:
            header = self._headers.get(node_id)
            if header:
                head.append(f"- {header}")

        body: list[str] = ["", "---", ""]
        for node_id in self._order:
            header = self._headers.get(node_id)
            if not header:
                continue
            body.append(f"## {header}")
            body.append("")
            records = self._sections.get(node_id) or []
            if not records:
                body.append("_This node did not run._")
                body.append("")
                continue
            for record in records:
                body.append(record)
                body.append("")

        if self.failed_tasks:
            body.extend(["## Failed tasks", ""])
            body.extend(
                f"- {title} — attempt limit reached"
                for title in self.failed_tasks
            )
            body.append("")

        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("\n".join(head + body).rstrip() + "\n", encoding="utf-8")
