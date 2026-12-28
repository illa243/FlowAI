from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CALIBRATION_FILE = "calibration.json"
EDIT_TARGETS = frozenset(
    {"skill_file", "task_prompt", "node_prompt", "node_instructions"}
)

CALIBRATION_SCHEMA: dict[str, Any] = {
    "summary": "string",
    "root_cause_category": "artifact|agent_strategy|engine_state|tool_failure",
    "root_cause": "string",
    "skills_used": ["string"],
    "skills_missing": ["string"],
    "node_reviews": [
        {
            "node_id": "string",
            "node_title": "string",
            "score": 0,
            "summary": "string",
            "findings": [
                {
                    "action": "string",
                    "assessment": (
                        "necessary | unnecessary | suboptimal | incorrect"
                    ),
                    "evidence": "string",
                    "better_alternative": "string",
                    "expected_gain": "string",
                }
            ],
            "recommendations": ["string"],
        }
    ],
    "points": [
        {
            "title": "string",
            "detail": "string",
            "images": [{"path": "string", "note": "string"}],
        }
    ],
    "edits": [
        {
            "target": (
                "skill_file | task_prompt | node_prompt | node_instructions"
            ),
            "path": "absolute path for skill_file",
            "skill": "skill name for skill_file",
            "node_id": "node ID for node_prompt and node_instructions",
            "task_id": "task ID for task_prompt",
            "label": "string",
            "rationale": "string",
            "before": "exact text currently in the file",
            "after": "replacement text",
        }
    ],
}


@dataclass(slots=True)
class RejectionImage:
    """Image the reviewer uses to illustrate an issue."""

    path: str
    note: str = ""

    def to_dict(self) -> dict[str, str]:
        return {"path": self.path, "note": self.note}


@dataclass(slots=True)
class RejectionPoint:
    """One reason for rejection, along with the user's perspective."""

    title: str
    detail: str = ""
    images: list[RejectionImage] = field(default_factory=list)
    user_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "detail": self.detail,
            "images": [image.to_dict() for image in self.images],
            "user_note": self.user_note,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> RejectionPoint:
        images = [
            RejectionImage(
                path=str(item.get("path", "")), note=str(item.get("note", ""))
            )
            for item in raw.get("images") or []
            if isinstance(item, dict) and str(item.get("path", "")).strip()
        ]
        return cls(
            title=str(raw.get("title", "")).strip() or "Untitled",
            detail=str(raw.get("detail", "")),
            images=images,
            user_note=str(raw.get("user_note", "")),
        )


@dataclass(slots=True)
class OptimizationFinding:
    """An action the node actually took and an assessment of its effectiveness."""

    action: str
    assessment: str = ""
    evidence: str = ""
    better_alternative: str = ""
    expected_gain: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "action": self.action,
            "assessment": self.assessment,
            "evidence": self.evidence,
            "better_alternative": self.better_alternative,
            "expected_gain": self.expected_gain,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> OptimizationFinding:
        return cls(
            action=str(raw.get("action", "")).strip() or "No action specified",
            assessment=str(raw.get("assessment", "")).strip(),
            evidence=str(raw.get("evidence", "")).strip(),
            better_alternative=str(raw.get("better_alternative", "")).strip(),
            expected_gain=str(raw.get("expected_gain", "")).strip(),
        )


@dataclass(slots=True)
class NodeOptimizationReview:
    """Effectiveness assessment for a single Flow node."""

    node_id: str
    node_title: str = ""
    score: int = 0
    summary: str = ""
    findings: list[OptimizationFinding] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "node_title": self.node_title,
            "score": self.score,
            "summary": self.summary,
            "findings": [finding.to_dict() for finding in self.findings],
            "recommendations": list(self.recommendations),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> NodeOptimizationReview:
        try:
            score = int(raw.get("score", 0))
        except (TypeError, ValueError):
            score = 0
        return cls(
            node_id=str(raw.get("node_id", "")).strip(),
            node_title=str(raw.get("node_title", "")).strip(),
            score=max(0, min(100, score)),
            summary=str(raw.get("summary", "")).strip(),
            findings=[
                OptimizationFinding.from_dict(item)
                for item in raw.get("findings", [])
                if isinstance(item, dict)
            ],
            recommendations=[
                str(item).strip()
                for item in raw.get("recommendations", [])
                if str(item).strip()
            ],
        )


@dataclass(slots=True)
class ProposedEdit:
    """An edit with the exact original text and its replacement."""

    target: str
    label: str = ""
    rationale: str = ""
    before: str = ""
    after: str = ""
    path: str = ""
    node_id: str = ""
    task_id: str = ""
    skill: str = ""
    accepted: bool = True

    @property
    def display_path(self) -> str:
        """Label for this edit in the file list."""
        if self.target == "skill_file":
            name = Path(self.path).name or self.path
            return f"{self.skill} / {name}" if self.skill else name
        if self.target == "task_prompt":
            return "Task prompt"
        if self.target == "node_prompt":
            return "Node prompt"
        return "Persistent node instructions"

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "label": self.label,
            "rationale": self.rationale,
            "before": self.before,
            "after": self.after,
            "path": self.path,
            "node_id": self.node_id,
            "task_id": self.task_id,
            "skill": self.skill,
            "accepted": self.accepted,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ProposedEdit:
        return cls(
            target=str(raw.get("target", "")),
            label=str(raw.get("label", "")),
            rationale=str(raw.get("rationale", "")),
            before=str(raw.get("before", "")),
            after=str(raw.get("after", "")),
            path=str(raw.get("path", "")),
            node_id=str(raw.get("node_id", "")),
            task_id=str(raw.get("task_id", "")),
            skill=str(raw.get("skill", "")),
            accepted=bool(raw.get("accepted", True)),
        )


@dataclass
class CalibrationReport:
    """All the information shown in the calibration dialog."""

    node_id: str
    node_title: str
    task_id: str
    task_title: str
    workflow_name: str
    attempt: int
    threshold: int
    verdict_reason: str = ""
    must_fix: list[str] = field(default_factory=list)
    summary: str = ""
    root_cause_category: str = "artifact"
    root_cause: str = ""
    points: list[RejectionPoint] = field(default_factory=list)
    node_reviews: list[NodeOptimizationReview] = field(default_factory=list)
    skills_used: list[str] = field(default_factory=list)
    skills_missing: list[str] = field(default_factory=list)
    edits: list[ProposedEdit] = field(default_factory=list)
    analysis_error: str = ""

    def accepted_edits(self) -> list[ProposedEdit]:
        return [edit for edit in self.edits if edit.accepted]

    def user_notes_text(self) -> str:
        """Combine the user's feedback into a single block for GrillMe."""
        lines = [
            f"- {point.title}: {point.user_note.strip()}"
            for point in self.points
            if point.user_note.strip()
        ]
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "node_title": self.node_title,
            "task_id": self.task_id,
            "task_title": self.task_title,
            "workflow_name": self.workflow_name,
            "attempt": self.attempt,
            "threshold": self.threshold,
            "verdict_reason": self.verdict_reason,
            "must_fix": list(self.must_fix),
            "summary": self.summary,
            "root_cause_category": self.root_cause_category,
            "root_cause": self.root_cause,
            "points": [point.to_dict() for point in self.points],
            "node_reviews": [review.to_dict() for review in self.node_reviews],
            "skills_used": list(self.skills_used),
            "skills_missing": list(self.skills_missing),
            "edits": [edit.to_dict() for edit in self.edits],
            "analysis_error": self.analysis_error,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> CalibrationReport:
        return cls(
            node_id=str(raw.get("node_id", "")),
            node_title=str(raw.get("node_title", "")),
            task_id=str(raw.get("task_id", "")),
            task_title=str(raw.get("task_title", "")),
            workflow_name=str(raw.get("workflow_name", "")),
            attempt=int(raw.get("attempt", 1)),
            threshold=int(raw.get("threshold", 1)),
            verdict_reason=str(raw.get("verdict_reason", "")),
            must_fix=[str(item) for item in raw.get("must_fix", [])],
            summary=str(raw.get("summary", "")),
            root_cause_category=str(
                raw.get("root_cause_category") or "artifact"
            ),
            root_cause=str(raw.get("root_cause", "")),
            points=[
                RejectionPoint.from_dict(item)
                for item in raw.get("points", [])
                if isinstance(item, dict)
            ],
            node_reviews=[
                NodeOptimizationReview.from_dict(item)
                for item in raw.get("node_reviews", [])
                if isinstance(item, dict)
            ],
            skills_used=[str(item) for item in raw.get("skills_used", [])],
            skills_missing=[str(item) for item in raw.get("skills_missing", [])],
            edits=[
                ProposedEdit.from_dict(item)
                for item in raw.get("edits", [])
                if isinstance(item, dict)
            ],
            analysis_error=str(raw.get("analysis_error", "")),
        )


def _edit_from_payload(raw: dict[str, Any]) -> ProposedEdit | None:
    """Accept edits only for known targets and actual changes to the text."""
    target = str(raw.get("target", "")).strip()
    if target not in EDIT_TARGETS:
        return None
    before = str(raw.get("before", ""))
    after = str(raw.get("after", ""))
    if before == after:
        return None
    return ProposedEdit(
        target=target,
        label=str(raw.get("label", "")).strip() or "Edit",
        rationale=str(raw.get("rationale", "")),
        before=before,
        after=after,
        path=str(raw.get("path", "")),
        node_id=str(raw.get("node_id", "")),
        task_id=str(raw.get("task_id", "")),
        skill=str(raw.get("skill", "")),
    )


def parse_report(
    payload: Any,
    *,
    node_id: str,
    node_title: str,
    task_id: str,
    task_title: str,
    workflow_name: str,
    attempt: int,
    threshold: int,
    reason: str,
    must_fix: list[str],
    skills_used: list[str],
) -> CalibrationReport:
    """Parse the agent's response into a report without interrupting the Flow."""
    report = CalibrationReport(
        node_id=node_id,
        node_title=node_title,
        task_id=task_id,
        task_title=task_title,
        workflow_name=workflow_name,
        attempt=attempt,
        threshold=threshold,
        verdict_reason=reason,
        must_fix=list(must_fix),
        skills_used=list(skills_used),
    )
    if not isinstance(payload, dict):
        report.analysis_error = (
            "The agent response did not match the schema. Only the reviewer's verdict is shown."
        )
    else:
        report.summary = str(payload.get("summary", "")).strip()
        category = str(
            payload.get("root_cause_category") or "artifact"
        ).strip().casefold()
        report.root_cause_category = (
            category
            if category in {"artifact", "agent_strategy", "engine_state", "tool_failure"}
            else "artifact"
        )
        report.root_cause = str(payload.get("root_cause", "")).strip()
        detected = [
            str(item) for item in payload.get("skills_used", []) if str(item)
        ]
        for name in detected:
            if name not in report.skills_used:
                report.skills_used.append(name)
        report.skills_missing = [
            str(item) for item in payload.get("skills_missing", []) if str(item)
        ]
        report.points = [
            RejectionPoint.from_dict(item)
            for item in payload.get("points", [])
            if isinstance(item, dict)
        ]
        report.node_reviews = [
            NodeOptimizationReview.from_dict(item)
            for item in payload.get("node_reviews", [])
            if isinstance(item, dict)
            and str(item.get("node_id", "")).strip()
        ]
        for item in payload.get("edits", []):
            if not isinstance(item, dict):
                continue
            edit = _edit_from_payload(item)
            if edit is not None:
                report.edits.append(edit)
    if not report.points:
        report.points = [
            RejectionPoint(title=str(item)) for item in must_fix if str(item)
        ]
    if not report.points and reason.strip():
        report.points = [RejectionPoint(title=reason.strip())]
    return report


def save_report(report: CalibrationReport, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / CALIBRATION_FILE
    target.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return target


def load_report(directory: Path) -> CalibrationReport | None:
    try:
        payload = json.loads(
            (directory / CALIBRATION_FILE).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    return CalibrationReport.from_dict(payload)
