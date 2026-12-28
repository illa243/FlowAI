from __future__ import annotations

import json
from pathlib import Path

import pytest

from flowai import codex_adapter
from flowai.calibration import CalibrationReport, RejectionPoint
from flowai.codex_adapter import CodexAdapter
from flowai.grill import (
    MATERIALS_OPTIONS,
    MATERIALS_QUESTION,
    OWN_ANSWER,
    GrillSession,
)
from flowai.models import FlowNode, Workflow


@pytest.fixture(autouse=True)
def _fake_codex(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLOWAI_FAKE_CODEX", "1")
    codex_adapter.FAKE_CALLS.clear()


def _workflow(attachment: Path | None = None) -> tuple[Workflow, FlowNode]:
    workflow = Workflow(name="Test")
    manager = FlowNode.create("tasks_manager")
    manager.config["tasks"] = [
        {
            "id": "t1",
            "prompt": "Analyze the market",
            "attachments": [str(attachment)] if attachment is not None else [],
        }
    ]
    workflow.nodes = [manager]
    return workflow, manager


def test_session_asks_then_finishes(tmp_path: Path) -> None:
    replies = [
        json.dumps(
            {
                "done": False,
                "question": "Which market should we analyze?",
                "options": ["Mobile games", "Web"],
                "rationale": "The target market is unclear",
            }
        ),
        json.dumps({"done": True, "question": "", "options": [], "rationale": ""}),
        json.dumps(
            {
                "summary": "Market: mobile games",
                "tasks": {"t1": "Analyze the market for mobile games"},
                "entry": "",
            }
        ),
    ]
    codex_adapter.FAKE_RESPONDER = lambda call: replies.pop(0)

    attachment = tmp_path / "market.md"
    attachment.write_text("# Market", encoding="utf-8")
    workflow, _manager = _workflow(attachment)
    with CodexAdapter() as codex:
        session = GrillSession(
            workflow,
            codex,
            "gpt-5.6-terra",
            tmp_path,
            reasoning_effort="high",
        )
        question = session.next_question()
        assert question is not None
        assert question.options[-1] == "Custom answer"
        session.answer("Mobile games")
        assert session.next_question() is None
        outcome = session.finish()
    assert outcome.rewritten_tasks["t1"].endswith("mobile games")
    assert "mobile games" in outcome.summary.lower()
    assert all(call["reasoning_effort"] == "high" for call in codex_adapter.FAKE_CALLS)
    assert all(
        call["attachments"] == [str(attachment)]
        for call in codex_adapter.FAKE_CALLS
    )
    assert str(attachment) in codex_adapter.FAKE_CALLS[0]["prompt"]


class FakeCodex:
    def __init__(self, answers: list[str]) -> None:
        self.answers = list(answers)
        self.calls: list[dict[str, object]] = []

    def run_agent(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        from flowai.codex_adapter import AgentRun

        text = self.answers.pop(0) if self.answers else '{"done": true}'
        return AgentRun(text=text, thread_id="grill-thread")


def make_workflow() -> Workflow:
    workflow = Workflow(name="Maps")
    manager = FlowNode.create("tasks_manager")
    manager.config["tasks"] = [
        {"id": "task-1", "prompt": "Create a map", "attachments": []}
    ]
    workflow.nodes.append(manager)
    return workflow


def make_calibration() -> CalibrationReport:
    return CalibrationReport(
        node_id="stop-1",
        node_title="Calibration Stop",
        task_id="task-1",
        task_title="Create a map",
        workflow_name="Maps",
        attempt=1,
        threshold=1,
        verdict_reason="Incorrect proportions",
        root_cause="The skill has no grid rule",
        points=[
            RejectionPoint(
                title="The grid shifted",
                detail="Objects are off the grid points",
                user_note="I want 64 px grid spacing",
            )
        ],
        skills_used=["birds-map"],
        skills_missing=["image-cutout"],
    )


def test_materials_question_offers_a_free_answer_last() -> None:
    assert MATERIALS_OPTIONS[-1] == OWN_ANSWER
    assert len(MATERIALS_OPTIONS) == 3
    assert "from scratch" in MATERIALS_QUESTION


def test_first_question_is_always_about_materials(tmp_path: Path) -> None:
    session = GrillSession(
        make_workflow(),
        FakeCodex(['{"done": true}']),
        "gpt-5.6-terra",
        tmp_path,
        calibration=make_calibration(),
        generated_files=["C:/out/map.png"],
    )
    question = session.next_question()
    assert question is not None
    assert question.text == MATERIALS_QUESTION
    assert question.options == MATERIALS_OPTIONS


def test_materials_question_is_not_sent_to_the_agent(tmp_path: Path) -> None:
    codex = FakeCodex(['{"done": true}'])
    session = GrillSession(
        make_workflow(),
        codex,
        "gpt-5.6-terra",
        tmp_path,
        calibration=make_calibration(),
    )
    session.next_question()
    assert codex.calls == []


def test_second_question_reaches_the_agent_with_the_answer(tmp_path: Path) -> None:
    codex = FakeCodex(
        ['{"done": false, "question": "What grid spacing should we use?", "options": ["64"]}']
    )
    session = GrillSession(
        make_workflow(),
        codex,
        "gpt-5.6-terra",
        tmp_path,
        calibration=make_calibration(),
    )
    session.next_question()
    session.answer(MATERIALS_OPTIONS[0])
    question = session.next_question()
    assert question is not None
    assert question.text == "What grid spacing should we use?"
    assert MATERIALS_QUESTION in str(codex.calls[0]["prompt"])


def test_calibration_context_reaches_the_prompt(tmp_path: Path) -> None:
    codex = FakeCodex(['{"done": true}'])
    session = GrillSession(
        make_workflow(),
        codex,
        "gpt-5.6-terra",
        tmp_path,
        calibration=make_calibration(),
    )
    session.next_question()
    session.answer(MATERIALS_OPTIONS[1])
    session.next_question()
    prompt = str(codex.calls[0]["prompt"])
    assert "Incorrect proportions" in prompt
    assert "I want 64 px grid spacing" in prompt
    assert "birds-map" in prompt
    assert "image-cutout" in prompt


def test_generated_files_are_listed_for_a_fresh_start(tmp_path: Path) -> None:
    codex = FakeCodex(['{"done": true}'])
    session = GrillSession(
        make_workflow(),
        codex,
        "gpt-5.6-terra",
        tmp_path,
        calibration=make_calibration(),
        generated_files=["C:/out/map.png"],
    )
    session.next_question()
    session.answer(MATERIALS_OPTIONS[1])
    session.next_question()
    assert "C:/out/map.png" in str(codex.calls[0]["prompt"])


def test_finish_demands_the_failed_task_be_rewritten(tmp_path: Path) -> None:
    codex = FakeCodex(['{"summary": "done", "tasks": {}}'])
    session = GrillSession(
        make_workflow(),
        codex,
        "gpt-5.6-terra",
        tmp_path,
        calibration=make_calibration(),
    )
    session.finish()
    assert "task-1" in str(codex.calls[0]["prompt"])
    assert "must" in str(codex.calls[0]["prompt"])


def test_session_without_calibration_behaves_as_before(tmp_path: Path) -> None:
    codex = FakeCodex(
        ['{"done": false, "question": "First?", "options": ["yes"]}']
    )
    session = GrillSession(make_workflow(), codex, "gpt-5.6-terra", tmp_path)
    question = session.next_question()
    assert question is not None
    assert question.text == "First?"


def test_review_feedback_context_is_grilled_without_the_materials_question(
    tmp_path: Path,
) -> None:
    codex = FakeCodex(
        [
            json.dumps(
                {
                    "done": False,
                    "question": "Keep the roof?",
                    "options": ["Yes", "No"],
                    "rationale": "There is a conflict",
                },
                ensure_ascii=False,
            )
        ]
    )
    session = GrillSession(
        make_workflow(),
        codex,
        "gpt-5.6-terra",
        tmp_path,
        review_feedback={
            "node_title": "Show the result",
            "verdict": False,
            "score": 72,
            "reason": "The outline intersects the tree",
            "must_fix": ["Redraw the outline"],
            "candidate_path": "C:/out/review.png",
            "user_note": "Leave the roof unchanged",
            "user_requirements": [
                "The greenhouse and the plants inside form a single group"
            ],
        },
    )

    question = session.next_question()

    assert question is not None
    assert question.text == "Keep the roof?"
    prompt = str(codex.calls[0]["prompt"])
    assert "The outline intersects the tree" in prompt
    assert "Leave the roof unchanged" in prompt
    assert "The greenhouse and the plants inside form a single group" in prompt
    assert MATERIALS_QUESTION not in prompt


def test_review_feedback_finish_returns_an_instruction_not_prompt_rewrites(
    tmp_path: Path,
) -> None:
    codex = FakeCodex(
        [
            json.dumps(
                {
                    "summary": "Geometry agreed",
                    "feedback": "Redraw the outline and preserve the roof",
                },
                ensure_ascii=False,
            )
        ]
    )
    session = GrillSession(
        make_workflow(),
        codex,
        "gpt-5.6-terra",
        tmp_path,
        review_feedback={
            "verdict": False,
            "reason": "The outline is inaccurate",
            "user_note": "Leave the roof unchanged",
        },
    )

    outcome = session.finish()

    assert outcome.feedback == "Redraw the outline and preserve the roof"
    assert outcome.rewritten_tasks == {}
    assert "Do not modify the Flow" in str(codex.calls[0]["prompt"])
