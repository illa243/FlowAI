from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .codex_adapter import CodexAdapter
from .models import Workflow, normalize_managed_tasks
from .templating import extract_json

OWN_ANSWER = "Custom answer"
MATERIALS_QUESTION = (
    "Would you like to reuse the generated materials or start from scratch?"
)
MATERIALS_OPTIONS = [
    "Reuse and refine the generated materials",
    "Start from scratch without relying on those materials",
    OWN_ANSWER,
]
FRESH_START_MARKER = "Start from scratch"

INSTRUCTIONS = (
    "Interview the user before starting a chain of agents. "
    "Find out what is missing so each task is unambiguous "
    "and verifiable. Ask EXACTLY ONE question at a time. "
    "Offer 2–4 specific answers for each question. "
    "Each option must make a real difference to the outcome. "
    "Skip questions already answered by the tasks or the conversation. "
    "When you have enough information, return done=true."
)
REVIEW_FEEDBACK_INSTRUCTIONS = (
    "Help the user specify revisions following a QA review. "
    "Use the QA verdict as context. The user's own directions take "
    "priority. Ask EXACTLY ONE question at a time. Do not ask again "
    "about anything that is already clear. Give 2–4 concrete "
    "options for each question. Once the executing node has clear "
    "instructions for the revisions, return done=true."
)

QUESTION_SCHEMA = {
    "done": False,
    "question": "string",
    "options": ["string"],
    "rationale": "string",
}

SUMMARY_SCHEMA = {
    "summary": "string",
    "tasks": {"task ID": "updated prompt"},
    "entry": "string",
}
REVIEW_FEEDBACK_SCHEMA = {
    "summary": "brief summary of the agreed decisions",
    "feedback": "final self-contained instructions for the executing node",
}


@dataclass(slots=True)
class GrillQuestion:
    text: str
    options: list[str] = field(default_factory=list)
    rationale: str = ""


@dataclass(slots=True)
class GrillOutcome:
    summary: str = ""
    rewritten_tasks: dict[str, str] = field(default_factory=dict)
    rewritten_entry: str = ""
    feedback: str = ""


class GrillSession:
    """Prompt clarification session run before a Flow starts."""

    def __init__(
        self,
        workflow: Workflow,
        codex: CodexAdapter,
        model: str,
        workspace: Path,
        reasoning_effort: str = "medium",
        calibration: Any | None = None,
        generated_files: list[str] | None = None,
        review_feedback: dict[str, Any] | None = None,
    ) -> None:
        self.workflow = workflow
        self.codex = codex
        self.model = model
        self.workspace = workspace
        self.reasoning_effort = reasoning_effort
        self.calibration = calibration
        self.generated_files = [str(path) for path in generated_files or []]
        self.review_feedback = dict(review_feedback or {})
        self.history: list[tuple[str, str]] = []
        self._thread_id = ""
        self._done = False
        self._last_question = ""
        self._asked_materials = False

    def _attachment_paths(self) -> list[Path]:
        paths: list[Path] = []
        seen: set[str] = set()
        for node in self.workflow.nodes:
            values: list[object] = list(node.config.get("attachments") or [])
            if node.kind == "tasks_manager":
                for task in normalize_managed_tasks(node.config.get("tasks")):
                    values.extend(task.get("attachments") or [])
            for value in values:
                path = Path(str(value)).expanduser()
                key = str(path)
                if key and key not in seen and path.is_file():
                    paths.append(path)
                    seen.add(key)
        for value in self.generated_files:
            path = Path(value).expanduser()
            key = str(path)
            if key and key not in seen and path.is_file():
                paths.append(path)
                seen.add(key)
        return paths

    @staticmethod
    def _append_attachments(lines: list[str], values: object) -> None:
        if not isinstance(values, (list, tuple)):
            return
        paths = [str(value).strip() for value in values if str(value).strip()]
        if paths:
            lines.append("Attachments:\n" + "\n".join(f"- {path}" for path in paths))

    def _flow_context(self) -> str:
        lines: list[str] = [f"# Flow “{self.workflow.name}”"]
        for node in self.workflow.nodes:
            lines.append(f"\n## Node {node.title} ({node.kind}, ID {node.id})")
            if node.kind == "tasks_manager":
                for index, task in enumerate(
                    normalize_managed_tasks(node.config.get("tasks")), start=1
                ):
                    lines.append(f"\n### Task {index} (ID {task['id']})")
                    lines.append(str(task.get("prompt", "")))
                    self._append_attachments(lines, task.get("attachments"))
                continue
            if node.kind == "entry":
                lines.append(str(node.config.get("text", "")))
                self._append_attachments(lines, node.config.get("attachments"))
                continue
            instructions = str(node.config.get("instructions", "")).strip()
            if instructions:
                lines.append(f"Instructions: {instructions}")
        return "\n".join(lines)

    def _history_text(self) -> str:
        if not self.history:
            return "No questions yet."
        return "\n".join(
            f"- Question: {question}\n  Answer: {answer}"
            for question, answer in self.history
        )

    def _calibration_text(self) -> str:
        """Describe the rejection and the user's recorded feedback."""
        report = self.calibration
        if report is None:
            return ""
        lines = [
            "# Why the previous attempt failed review",
            f"Task: {report.task_title} (ID {report.task_id})",
        ]
        if report.verdict_reason.strip():
            lines.append(f"Reviewer's verdict: {report.verdict_reason}")
        if report.root_cause.strip():
            lines.append(f"Reason: {report.root_cause}")
        for index, point in enumerate(report.points, start=1):
            lines.append(f"{index}. {point.title}")
            if point.detail.strip():
                lines.append(f"   {point.detail}")
            for image in point.images:
                lines.append(f"   Illustration: {image.path} — {image.note}")
        notes = report.user_notes_text()
        if notes:
            lines.extend(
                [
                    "",
                    "# The user's feedback is binding",
                    notes,
                ]
            )
        if report.skills_used:
            lines.append(
                "\nSkills used by the agent: " + ", ".join(report.skills_used)
            )
        if report.skills_missing:
            lines.append(
                "Skills the reviewer identified as missing: "
                + ", ".join(report.skills_missing)
            )
        if self.generated_files:
            lines.extend(
                [
                    "",
                    "# Files created on the previous attempt",
                    *(f"- {path}" for path in self.generated_files),
                ]
            )
        return "\n".join(lines)

    def _review_feedback_text(self) -> str:
        if not self.review_feedback:
            return ""
        review = self.review_feedback
        verdict = "TRUE" if bool(review.get("verdict")) else "FALSE"
        lines = [
            "# QA review of the current result",
            f"Node: {review.get('node_title', 'Result')}",
            f"Verdict: {verdict}",
        ]
        score = review.get("score")
        if score is not None and score != "":
            lines.append(f"Score: {score}")
        reason = str(review.get("reason") or "").strip()
        if reason:
            lines.append(f"Reason: {reason}")
        must_fix = review.get("must_fix")
        if isinstance(must_fix, list) and must_fix:
            lines.extend(
                ["Required QA fixes:"]
                + [f"- {item}" for item in must_fix if str(item).strip()]
            )
        candidate = str(review.get("candidate_path") or "").strip()
        if candidate:
            lines.append(f"Output file: {candidate}")
        user_note = str(review.get("user_note") or "").strip()
        if user_note:
            lines.extend(
                [
                    "",
                    "# Previous user instructions are binding",
                    user_note,
                ]
            )
        requirements = review.get("user_requirements")
        if isinstance(requirements, list) and requirements:
            lines.extend(
                [
                    "",
                    "# Decisions already made by the user must stand",
                    *(
                        f"- {item}"
                        for item in requirements
                        if str(item).strip()
                    ),
                ]
            )
        transcript = review.get("grill_transcript")
        if isinstance(transcript, list) and transcript:
            lines.extend(["", "# Keep the previous GrillMe conversation"])
            for item in transcript:
                if not isinstance(item, dict):
                    continue
                question = str(item.get("question") or "").strip()
                answer = str(item.get("answer") or "").strip()
                if question or answer:
                    lines.append(f"- Question: {question}\n  Answer: {answer}")
        return "\n".join(lines)

    def _ask(self, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        instructions = (
            REVIEW_FEEDBACK_INSTRUCTIONS if self.review_feedback else INSTRUCTIONS
        )
        run = self.codex.run_agent(
            prompt=prompt,
            developer_instructions=instructions
            + "\n\nReply only with JSON matching this schema:\n"
            + json.dumps(schema, ensure_ascii=False, indent=2),
            model=self.model,
            sandbox="read-only",
            workspace=self.workspace,
            reasoning_effort=self.reasoning_effort,
            attachments=self._attachment_paths(),
            resume_thread_id=self._thread_id,
        )
        self._thread_id = run.thread_id or self._thread_id
        parsed = extract_json(run.text)
        if not isinstance(parsed, dict):
            raise ValueError("GrillMe did not return JSON")  # noqa: TRY004
        return parsed

    def next_question(self) -> GrillQuestion | None:
        if self._done:
            return None
        if self.calibration is not None and not self._asked_materials:
            self._asked_materials = True
            self._last_question = MATERIALS_QUESTION
            return GrillQuestion(
                text=MATERIALS_QUESTION,
                options=list(MATERIALS_OPTIONS),
                rationale="This answer determines the entire next prompt",
            )
        prompt = (
            f"{self._flow_context()}\n\n"
            f"{self._calibration_text()}\n\n"
            f"{self._review_feedback_text()}\n\n"
            f"# What we know so far\n{self._history_text()}\n\n"
            "Ask the next question or return done=true."
        )
        parsed = self._ask(prompt, QUESTION_SCHEMA)
        question_text = str(parsed.get("question", "")).strip()
        if bool(parsed.get("done")) or not question_text:
            self._done = True
            self._last_question = ""
            return None
        options = [
            str(item).strip()
            for item in parsed.get("options", [])
            if str(item).strip() and str(item).strip() != OWN_ANSWER
        ]
        options.append(OWN_ANSWER)
        self._last_question = question_text
        return GrillQuestion(
            text=question_text,
            options=options,
            rationale=str(parsed.get("rationale", "")).strip(),
        )

    def answer(self, text: str) -> None:
        self.record(self._last_question, text)

    def record(self, question: str, answer: str) -> None:
        self.history.append((question, answer))
        self._last_question = ""

    def finish(self) -> GrillOutcome:
        if self.review_feedback:
            prompt = (
                f"{self._flow_context()}\n\n"
                f"{self._review_feedback_text()}\n\n"
                f"# Decisions agreed with the user\n{self._history_text()}\n\n"
                "Write the final revision instructions for the node that receives the result "
                "of the FALSE branch. Do not modify the Flow or rewrite the original prompts. "
                "Feedback must be specific and self-contained. "
                "Combine QA must_fix items, direct user instructions and decisions "
                "from the discussion. Resolve conflicts in favor of the user."
            )
            parsed = self._ask(prompt, REVIEW_FEEDBACK_SCHEMA)
            return GrillOutcome(
                summary=str(parsed.get("summary", "")).strip(),
                feedback=str(parsed.get("feedback", "")).strip(),
            )
        demand = ""
        if self.calibration is not None:
            demand = (
                f"You must rewrite the prompt for task {self.calibration.task_id} "
                "because it failed review. Change other tasks "
                "only if the agreed decisions affect them.\n"
            )
            if any(FRESH_START_MARKER in answer for _question, answer in self.history):
                demand += (
                    "The user chose to start over. The prompt must explicitly "
                    "instruct the agent to ignore previously created files "
                    "and list those files. Leave the files themselves unchanged.\n"
                )
        prompt = (
            f"{self._flow_context()}\n\n"
            f"{self._calibration_text()}\n\n"
            f"# Decisions agreed with the user\n{self._history_text()}\n\n"
            f"{demand}"
            "Rewrite the prompts of tasks affected by the agreed decisions. "
            "Omit unrelated tasks from tasks and leave them unchanged. "
            "Keep the original language and structure. Add specific details. "
            "Summarize the decisions briefly in summary."
        )
        parsed = self._ask(prompt, SUMMARY_SCHEMA)
        tasks = parsed.get("tasks")
        rewritten = (
            {str(key): str(value) for key, value in tasks.items()}
            if isinstance(tasks, dict)
            else {}
        )
        return GrillOutcome(
            summary=str(parsed.get("summary", "")).strip(),
            rewritten_tasks=rewritten,
            rewritten_entry=str(parsed.get("entry", "")).strip(),
        )
