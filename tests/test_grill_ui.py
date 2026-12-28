from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("FLOWAI_FAKE_CODEX", "1")

from PySide6.QtWidgets import QApplication

from flowai.calibration import CalibrationReport, RejectionPoint
from flowai.grill import (
    MATERIALS_OPTIONS,
    MATERIALS_QUESTION,
    GrillOutcome,
    GrillQuestion,
)
from flowai.models import FlowNode, Workflow
from flowai.ui.grill_dialog import GrillDialog


def application() -> QApplication:
    return QApplication.instance() or QApplication([])


def _workflow() -> Workflow:
    workflow = Workflow(name="Test")
    manager = FlowNode.create("tasks_manager")
    manager.config["tasks"] = [
        {"id": "t1", "prompt": "Old task", "attachments": []}
    ]
    workflow.nodes = [manager]
    return workflow


def test_question_options_are_vertical_buttons(tmp_path: Path) -> None:
    application()
    dialog = GrillDialog(_workflow(), "gpt-5.6-terra", tmp_path)
    dialog.show_question(
        GrillQuestion(
            text="Which market?",
            options=["Mobile games", "Web", "Custom answer"],
            rationale="More detail needed",
        )
    )
    assert [button.text() for button in dialog.option_buttons] == [
        "Mobile games",
        "Web",
        "Custom answer",
    ]
    dialog.deleteLater()


def test_ready_page_shows_diff(tmp_path: Path) -> None:
    application()
    dialog = GrillDialog(_workflow(), "gpt-5.6-terra", tmp_path)
    dialog.show_outcome(
        GrillOutcome(
            summary="Market: mobile games",
            rewritten_tasks={"t1": "New task"},
        )
    )
    assert "Old task" in dialog.diff_text()
    assert "New task" in dialog.diff_text()
    dialog.deleteLater()


def make_calibration() -> CalibrationReport:
    return CalibrationReport(
        node_id="stop-1",
        node_title="Calibration Stop",
        task_id="task-1",
        task_title="Create a map",
        workflow_name="Maps",
        attempt=1,
        threshold=1,
        points=[RejectionPoint(title="The grid shifted")],
    )


def test_dialog_passes_calibration_to_the_worker(tmp_path: Path) -> None:
    application()
    dialog = GrillDialog(
        _workflow(),
        "gpt-5.6-terra",
        tmp_path,
        calibration=make_calibration(),
        generated_files=["C:/out/map.png"],
    )
    dialog._start_worker()
    assert dialog._worker is not None
    assert dialog._worker.calibration is not None
    assert dialog._worker.generated_files == ["C:/out/map.png"]
    dialog._stop_thread()
    if dialog._thread is not None:
        dialog._thread.wait(3000)
    dialog.close()


def test_dialog_titles_itself_as_a_regeneration(tmp_path: Path) -> None:
    application()
    dialog = GrillDialog(
        _workflow(),
        "gpt-5.6-terra",
        tmp_path,
        calibration=make_calibration(),
    )
    assert "Regenerate" in dialog.windowTitle()
    dialog.close()


def test_dialog_keeps_the_plain_title_without_calibration(tmp_path: Path) -> None:
    application()
    dialog = GrillDialog(_workflow(), "gpt-5.6-terra", tmp_path)
    assert dialog.windowTitle() == "GrillMe"
    dialog.close()


def test_materials_question_renders_three_buttons(tmp_path: Path) -> None:
    application()
    dialog = GrillDialog(
        _workflow(),
        "gpt-5.6-terra",
        tmp_path,
        calibration=make_calibration(),
    )
    dialog.show_question(
        GrillQuestion(text=MATERIALS_QUESTION, options=list(MATERIALS_OPTIONS))
    )
    assert len(dialog.option_buttons) == 3
    assert dialog.question_text.text() == MATERIALS_QUESTION
    dialog.close()


def test_review_feedback_mode_shows_an_editable_instruction(tmp_path: Path) -> None:
    application()
    dialog = GrillDialog(
        _workflow(),
        "gpt-5.6-terra",
        tmp_path,
        review_feedback={"verdict": False, "reason": "The outline is inaccurate"},
    )
    dialog.show_outcome(
        GrillOutcome(
            summary="Revisions agreed",
            feedback="Redraw only the outer outline",
        )
    )

    assert "Discuss revisions" in dialog.windowTitle()
    assert dialog.run_button.text() == "Send revisions"
    assert dialog.edit_button.isHidden()
    assert "outer outline" in dialog.diff_text()
    dialog.feedback_editor.setPlainText("Do not change the roof")
    dialog._decide("run")

    assert dialog.outcome is not None
    assert dialog.outcome.feedback == "Do not change the roof"
    dialog.close()


def test_dialog_emits_each_answer_for_incremental_persistence(
    tmp_path: Path,
) -> None:
    application()
    dialog = GrillDialog(
        _workflow(),
        "gpt-5.6-terra",
        tmp_path,
        review_feedback={
            "verdict": False,
            "grill_transcript": [{"question": "What should change?", "answer": "Outline"}],
        },
    )
    snapshots: list[list[dict[str, str]]] = []
    dialog.transcript_changed.connect(snapshots.append)
    dialog.show_question(
        GrillQuestion(text="What should stay?", options=["Roof", "Custom answer"])
    )

    dialog._submit("Roof")

    assert snapshots == [
        [
            {"question": "What should change?", "answer": "Outline"},
            {"question": "What should stay?", "answer": "Roof"},
        ]
    ]
    dialog.close()
