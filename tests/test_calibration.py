from __future__ import annotations

import json
from pathlib import Path

import pytest

from flowai import codex_adapter
from flowai.apply_edits import apply_edits, pin_skills
from flowai.calibration import (
    CALIBRATION_FILE,
    CALIBRATION_SCHEMA,
    EDIT_TARGETS,
    CalibrationReport,
    ProposedEdit,
    RejectionPoint,
    load_report,
    parse_report,
    save_report,
)
from flowai.engine import RunCheckpoint, WorkflowRunner
from flowai.models import FlowEdge, FlowNode, Workflow
from flowai.persistence import load_workflow, save_workflow
from flowai.run_history import (
    CHECKPOINT_FILE,
    clear_checkpoint,
    find_pending_run,
    load_checkpoint,
    save_checkpoint,
)

CONTEXT = {
    "node_id": "n1",
    "node_title": "Calibration Stop",
    "task_id": "t1",
    "task_title": "Create a map",
    "workflow_name": "Maps",
    "attempt": 1,
    "threshold": 1,
    "reason": "Incorrect proportions",
    "must_fix": ["Align the grid"],
    "skills_used": ["birds-map"],
}


@pytest.fixture(autouse=True)
def _fake_codex(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLOWAI_FAKE_CODEX", "1")
    codex_adapter.FAKE_CALLS.clear()
    monkeypatch.setattr(codex_adapter, "FAKE_RESPONDER", None)


def test_schema_names_every_edit_target() -> None:
    assert EDIT_TARGETS == {
        "skill_file",
        "task_prompt",
        "node_prompt",
        "node_instructions",
    }
    assert "edits" in CALIBRATION_SCHEMA
    assert "points" in CALIBRATION_SCHEMA
    assert "node_reviews" in CALIBRATION_SCHEMA


def test_parse_report_reads_a_full_answer() -> None:
    payload = {
        "summary": "The skill does not describe scale",
        "root_cause": "SKILL.md has no grid rule",
        "skills_used": ["birds-map"],
        "skills_missing": ["image-cutout"],
        "points": [
            {
                "title": "The grid shifted",
                "detail": "Objects are off the grid points",
                "images": [{"path": "C:/out/map.png", "note": "Left side"}],
            }
        ],
        "edits": [
            {
                "target": "skill_file",
                "path": "C:/skills/birds-map/SKILL.md",
                "skill": "birds-map",
                "label": "Add a grid rule",
                "rationale": "Otherwise the agent places objects between grid points",
                "before": "## Composition\nArrange the objects nicely.",
                "after": "## Composition\nPlace objects exactly on grid points.",
            }
        ],
    }
    report = parse_report(payload, **CONTEXT)
    assert report.summary == "The skill does not describe scale"
    assert report.skills_missing == ["image-cutout"]
    assert report.points[0].title == "The grid shifted"
    assert report.points[0].images[0].note == "Left side"
    assert report.points[0].user_note == ""
    assert report.edits[0].target == "skill_file"
    assert report.edits[0].accepted is True
    assert report.edits[0].display_path == "birds-map / SKILL.md"


def test_parse_report_reads_node_optimization_reviews() -> None:
    payload = {
        "node_reviews": [
            {
                "node_id": "exec-1",
                "node_title": "Executor",
                "score": 87,
                "summary": "Unnecessary reread.",
                "findings": [
                    {
                        "action": "Read the same large file again",
                        "assessment": "suboptimal",
                        "evidence": "Steps 3 and 7 are identical",
                        "better_alternative": "Save the initial result",
                        "expected_gain": "One fewer long call",
                    }
                ],
                "recommendations": ["Cache the result of the read"],
            }
        ]
    }
    report = parse_report(payload, **CONTEXT)
    review = report.node_reviews[0]
    assert review.node_id == "exec-1"
    assert review.score == 87
    assert review.findings[0].assessment == "suboptimal"
    assert review.findings[0].expected_gain == "One fewer long call"


def test_old_report_without_node_reviews_remains_compatible() -> None:
    report = CalibrationReport.from_dict(
        {
            "node_id": "stop-1",
            "task_id": "task-1",
            "attempt": 1,
            "threshold": 1,
            "summary": "Legacy format",
        }
    )
    assert report.summary == "Legacy format"
    assert report.node_reviews == []


def test_parse_report_falls_back_to_must_fix_when_points_are_missing() -> None:
    report = parse_report({"summary": "Bad"}, **CONTEXT)
    assert [point.title for point in report.points] == ["Align the grid"]
    assert report.edits == []


def test_parse_report_drops_edits_with_an_unknown_target() -> None:
    payload = {
        "edits": [
            {"target": "scripts", "before": "a", "after": "b", "label": "no"},
            {
                "target": "task_prompt",
                "before": "a",
                "after": "b",
                "label": "yes",
                "task_id": "t1",
            },
        ]
    }
    report = parse_report(payload, **CONTEXT)
    assert [edit.label for edit in report.edits] == ["yes"]


def test_parse_report_drops_edits_that_change_nothing() -> None:
    payload = {
        "edits": [
            {
                "target": "task_prompt",
                "before": "same",
                "after": "same",
                "label": "empty edit",
                "task_id": "t1",
            }
        ]
    }
    assert parse_report(payload, **CONTEXT).edits == []


def test_parse_report_survives_a_non_dict_answer() -> None:
    report = parse_report("the agent replied with plain text", **CONTEXT)
    assert report.analysis_error
    assert [point.title for point in report.points] == ["Align the grid"]


def test_report_round_trips_through_disk(tmp_path: Path) -> None:
    report = parse_report(
        {
            "summary": "Brief",
            "points": [{"title": "Item", "detail": "Description", "images": []}],
            "node_reviews": [
                {
                    "node_id": "exec-1",
                    "node_title": "Executor",
                    "score": 92,
                    "summary": "Almost optimal",
                    "findings": [],
                    "recommendations": [],
                }
            ],
            "edits": [
                {
                    "target": "node_instructions",
                    "node_id": "exec-1",
                    "label": "Add a requirement",
                    "before": "before",
                    "after": "after",
                }
            ],
        },
        **CONTEXT,
    )
    report.points[0].user_note = "My feedback"
    report.edits[0].accepted = False
    path = save_report(report, tmp_path)
    restored = load_report(tmp_path)
    assert path.name == CALIBRATION_FILE
    assert restored is not None
    assert restored.points[0].user_note == "My feedback"
    assert restored.edits[0].accepted is False
    assert restored.task_title == "Create a map"
    assert restored.node_reviews[0].node_title == "Executor"
    assert restored.node_reviews[0].score == 92
    assert json.loads(path.read_text(encoding="utf-8"))["attempt"] == 1


def test_load_report_returns_none_when_nothing_is_saved(tmp_path: Path) -> None:
    assert load_report(tmp_path) is None


def test_load_report_returns_none_for_a_broken_file(tmp_path: Path) -> None:
    (tmp_path / CALIBRATION_FILE).write_text("not json", encoding="utf-8")
    assert load_report(tmp_path) is None


def test_user_notes_text_collects_only_filled_notes() -> None:
    report = CalibrationReport(
        node_id="n1",
        node_title="Stop",
        task_id="t1",
        task_title="Assignment",
        workflow_name="Flow",
        attempt=1,
        threshold=1,
        points=[
            RejectionPoint(title="One", user_note="Fix it this way"),
            RejectionPoint(title="Two", user_note="   "),
        ],
    )
    assert report.user_notes_text() == "- One: Fix it this way"


def test_accepted_edits_filters_by_flag() -> None:
    report = CalibrationReport(
        node_id="n1",
        node_title="Stop",
        task_id="t1",
        task_title="Assignment",
        workflow_name="Flow",
        attempt=1,
        threshold=1,
        edits=[
            ProposedEdit(target="task_prompt", label="yes", before="a", after="b"),
            ProposedEdit(
                target="task_prompt",
                label="no",
                before="a",
                after="b",
                accepted=False,
            ),
        ],
    )
    assert [edit.label for edit in report.accepted_edits()] == ["yes"]


def build_flow(workspace: Path) -> tuple[Workflow, dict[str, FlowNode]]:
    workflow = Workflow(name="Calibration", workspace=str(workspace))
    manager = FlowNode.create("tasks_manager")
    manager.config["tasks"] = [
        {"id": "task-1", "prompt": "Create a map", "attachments": []}
    ]
    executor = FlowNode.create("executor")
    executor.config["model"] = "executor-model"
    reviewer = FlowNode.create("task_reviewer")
    reviewer.config["model"] = "reviewer-model"
    result = FlowNode.create("result")
    stop = FlowNode.create("calibrator")
    stop.config["model"] = "calibrator-model"
    # These tests exercise the Optimizer dialog itself. Production defaults
    # wait for two repeated defects before Attention.
    stop.config["false_threshold"] = 1
    optimizer_retry = FlowEdge.create(stop.id, executor.id)
    optimizer_retry.source_path = "data.retry_context"
    optimizer_retry.target_variable = "prompt"
    workflow.nodes.extend([manager, executor, reviewer, result, stop])
    workflow.edges.extend(
        [
            FlowEdge.create(manager.id, executor.id, "next"),
            FlowEdge.create(executor.id, reviewer.id),
            FlowEdge.create(reviewer.id, result.id),
            FlowEdge.create(result.id, manager.id, "true"),
            FlowEdge.create(result.id, stop.id, "false"),
            optimizer_retry,
        ]
    )
    for edge in workflow.edges:
        if edge.source == reviewer.id:
            edge.source_path = "data"
            edge.target_variable = "review"
    return workflow, {
        "manager": manager,
        "executor": executor,
        "reviewer": reviewer,
        "result": result,
        "stop": stop,
    }


def rejecting_responder(payload: object) -> str:
    call = dict(payload)  # type: ignore[arg-type]
    model = call.get("model")
    if model == "reviewer-model":
        return json.dumps(
            {
                "verdict": False,
                "score": 3,
                "reason": "Incorrect proportions",
                "must_fix": ["Align the grid"],
            },
            ensure_ascii=False,
        )
    if model == "calibrator-model":
        return json.dumps(
            {
                "summary": "The skill does not describe the grid",
                "root_cause": "SKILL.md has no rule",
                "skills_missing": ["birds-map"],
                "points": [
                    {"title": "The grid shifted", "detail": "", "images": []}
                ],
                "edits": [
                    {
                        "target": "task_prompt",
                        "task_id": "task-1",
                        "label": "Clarify the grid",
                        "before": "Create a map",
                        "after": "Create a map with objects on grid points",
                    }
                ],
            },
            ensure_ascii=False,
        )
    return "done"


def test_calibrator_pauses_the_flow_on_the_first_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(codex_adapter, "FAKE_RESPONDER", rejecting_responder)
    workflow, nodes = build_flow(tmp_path)
    events: list[dict] = []
    runner = WorkflowRunner(
        workflow, on_event=events.append, run_directory=tmp_path / "run"
    )
    runner.run()
    request = next(
        event["request"]
        for event in events
        if event["type"] == "intervention_required"
    )
    assert request["type"] == "calibration"
    assert request["node_id"] == nodes["stop"].id
    assert request["trigger"] == "qa_rejection"
    assert "The reviewer rejected" in request["question"]
    report = request["report"]
    assert report["task_id"] == "task-1"
    assert report["points"][0]["title"] == "The grid shifted"
    assert report["edits"][0]["target"] == "task_prompt"
    assert sum(
        call["model"] == "executor-model"
        for call in codex_adapter.FAKE_CALLS
    ) == 1
    assert (tmp_path / "run" / "calibration.json").is_file()


def test_calibrator_identifies_user_feedback_instead_of_qa_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def responder(payload: object) -> str:
        call = dict(payload)  # type: ignore[arg-type]
        if call.get("model") == "reviewer-model":
            return json.dumps(
                {
                    "verdict": True,
                    "score": 95,
                    "reason": "The result is correct",
                    "must_fix": [],
                },
                ensure_ascii=False,
            )
        return rejecting_responder(payload)

    monkeypatch.setattr(codex_adapter, "FAKE_RESPONDER", responder)
    workflow, nodes = build_flow(tmp_path)
    nodes["result"].config["wait_for_confirmation"] = True
    run_directory = tmp_path / "run"

    first = WorkflowRunner(workflow, run_directory=run_directory)
    checkpoint = first.run()
    assert first.outputs[nodes["result"].id].status == "waiting"

    feedback = "Group the kiosk with the products"
    events: list[dict] = []
    resumed = WorkflowRunner(
        workflow,
        checkpoint=RunCheckpoint.from_dict(checkpoint.to_dict()),
        intervention_responses={
            nodes["result"].id: {
                "action": "continue_with_feedback",
                "note": feedback,
            }
        },
        run_directory=run_directory,
        on_event=events.append,
    )
    resumed.run()

    request = next(
        event["request"]
        for event in events
        if event["type"] == "intervention_required"
        and event.get("request", {}).get("type") == "calibration"
    )
    assert request["trigger"] == "user_feedback"
    assert "The user requested changes" in request["question"]
    assert "The reviewer rejected" not in request["question"]


def test_calibrator_resumes_the_reviewer_thread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(codex_adapter, "FAKE_RESPONDER", rejecting_responder)
    workflow, _nodes = build_flow(tmp_path)
    WorkflowRunner(workflow, run_directory=tmp_path / "run").run()
    reviewer_call = next(
        call for call in codex_adapter.FAKE_CALLS if call["model"] == "reviewer-model"
    )
    calibrator_call = next(
        call
        for call in codex_adapter.FAKE_CALLS
        if call["model"] == "calibrator-model"
    )
    assert calibrator_call["resumed"] is True
    assert calibrator_call["thread_id"] == reviewer_call["thread_id"]


def test_threshold_two_lets_the_flow_retry_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(codex_adapter, "FAKE_RESPONDER", rejecting_responder)
    workflow, nodes = build_flow(tmp_path)
    nodes["stop"].config["false_threshold"] = 2
    events: list[dict] = []
    WorkflowRunner(
        workflow, on_event=events.append, run_directory=tmp_path / "run"
    ).run()
    executor_calls = [
        call for call in codex_adapter.FAKE_CALLS if call["model"] == "executor-model"
    ]
    assert len(executor_calls) == 2
    assert any(event["type"] == "intervention_required" for event in events)


def test_optimizer_is_ordered_before_the_false_retry(tmp_path: Path) -> None:
    workflow, nodes = build_flow(tmp_path)
    order = workflow.topological_order()
    assert order.index(nodes["stop"].id) < order.index(nodes["executor"].id)


def test_auto_skip_round_trips_through_flow_json(tmp_path: Path) -> None:
    workflow, nodes = build_flow(tmp_path)
    nodes["stop"].config["auto_skip"] = True
    path = save_workflow(workflow, tmp_path / "optimizer.flowai.json")
    restored = load_workflow(path)
    restored_stop = restored.find(nodes["stop"].id)
    assert restored_stop is not None
    assert restored_stop.config["auto_skip"] is True


def test_auto_skip_uses_no_model_report_or_intervention(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(codex_adapter, "FAKE_RESPONDER", rejecting_responder)
    workflow, nodes = build_flow(tmp_path)
    nodes["stop"].config["auto_skip"] = True
    events: list[dict] = []
    run_directory = tmp_path / "run"
    runner = WorkflowRunner(
        workflow, on_event=events.append, run_directory=run_directory
    )
    runner.run()

    assert not any(
        call["model"] == "calibrator-model"
        for call in codex_adapter.FAKE_CALLS
    )
    assert not any(
        event["type"] == "intervention_required"
        and event.get("request", {}).get("type") == "calibration"
        for event in events
    )
    assert any(event["type"] == "calibration_skipped" for event in events)
    assert runner.checkpoint.calibration_attempts == {}
    assert not (run_directory / CALIBRATION_FILE).exists()


def test_every_consecutive_false_opens_optimizer_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(codex_adapter, "FAKE_RESPONDER", rejecting_responder)
    workflow, nodes = build_flow(tmp_path)
    nodes["result"].config["false_limit"] = 5
    nodes["result"].config["task_attempt_limit"] = 5
    events: list[dict] = []
    runner = WorkflowRunner(
        workflow, on_event=events.append, run_directory=tmp_path / "run"
    )

    runner.run()
    runner.intervention_responses[nodes["stop"].id] = {"action": "continue"}
    runner.run()

    requests = [
        event["request"]
        for event in events
        if event["type"] == "intervention_required"
        and event.get("request", {}).get("type") == "calibration"
    ]
    assert [request["report"]["attempt"] for request in requests] == [1, 2]
    assert sum(
        call["model"] == "calibrator-model"
        for call in codex_adapter.FAKE_CALLS
    ) == 2


def test_optimizer_receives_executor_qa_steps_and_work_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workflow, nodes = build_flow(tmp_path)
    nodes["executor"].title = "Executor"
    nodes["reviewer"].title = "QA"
    nodes["stop"].title = "Optimizer"
    nodes["stop"].config.update(
        {
            "memory": "fresh",
            "reviewed_nodes": [nodes["executor"].id, nodes["reviewer"].id],
            "prompt": "{{reviewed_nodes}}\n{{protocol_path}}",
        }
    )
    audit = FlowNode.create("work_reviewer")
    audit.title = "Audit"
    workflow.nodes.append(audit)

    def responder(payload: object) -> str:
        call = dict(payload)  # type: ignore[arg-type]
        if call.get("model") == "reviewer-model":
            return json.dumps(
                {
                    "verdict": False,
                    "score": 3,
                    "reason": "Incorrect proportions",
                    "must_fix": ["Align the grid"],
                },
                ensure_ascii=False,
            )
        if call.get("model") == "calibrator-model":
            return json.dumps(
                {
                    "summary": "A shorter route exists",
                    "node_reviews": [
                        {
                            "node_id": nodes["executor"].id,
                            "node_title": "Obsolete name",
                            "score": 70,
                            "summary": "Unnecessary action",
                            "findings": [],
                            "recommendations": ["Shorten the route"],
                        },
                        {
                            "node_id": nodes["reviewer"].id,
                            "node_title": "Obsolete name",
                            "score": 80,
                            "summary": "The check is inaccurate",
                            "findings": [],
                            "recommendations": ["Add evidence"],
                        },
                    ],
                    "edits": [
                        {
                            "target": "node_instructions",
                            "node_id": nodes["executor"].id,
                            "label": "Executor instructions",
                            "before": "a",
                            "after": "b",
                        },
                        {
                            "target": "node_prompt",
                            "node_id": nodes["executor"].id,
                            "label": "Executor prompt forbidden",
                            "before": "a",
                            "after": "b",
                        },
                        {
                            "target": "node_instructions",
                            "node_id": nodes["reviewer"].id,
                            "label": "QA instructions",
                            "before": "a",
                            "after": "b",
                        },
                        {
                            "target": "node_prompt",
                            "node_id": nodes["reviewer"].id,
                            "label": "QA prompt",
                            "before": "a",
                            "after": "b",
                        },
                        {
                            "target": "task_prompt",
                            "task_id": "task-1",
                            "label": "Task prompt forbidden",
                            "before": "a",
                            "after": "b",
                        },
                    ],
                },
                ensure_ascii=False,
            )
        return "done"

    monkeypatch.setattr(codex_adapter, "FAKE_RESPONDER", responder)
    events: list[dict] = []
    WorkflowRunner(
        workflow, on_event=events.append, run_directory=tmp_path / "run"
    ).run()

    calibrator_call = next(
        call
        for call in codex_adapter.FAKE_CALLS
        if call["model"] == "calibrator-model"
    )
    assert calibrator_call["resumed"] is False
    assert any(
        Path(path).name == "work-review.md"
        for path in calibrator_call["attachments"]
    )
    assert nodes["executor"].id in calibrator_call["prompt"]
    assert nodes["reviewer"].id in calibrator_call["prompt"]
    assert '"duration_seconds"' in calibrator_call["prompt"]
    assert '"steps"' in calibrator_call["prompt"]
    assert '"generated_files"' in calibrator_call["prompt"]
    assert "Incorrect proportions" in calibrator_call["prompt"]

    request = next(
        event["request"]
        for event in events
        if event["type"] == "intervention_required"
    )
    assert [
        (review["node_id"], review["node_title"])
        for review in request["report"]["node_reviews"]
    ] == [
        (nodes["executor"].id, "Executor"),
        (nodes["reviewer"].id, "QA"),
    ]
    assert [edit["label"] for edit in request["report"]["edits"]] == [
        "Executor instructions",
        "QA instructions",
        "QA prompt",
    ]


def test_calibrator_is_not_seeded_into_the_initial_queue(tmp_path: Path) -> None:
    workflow, nodes = build_flow(tmp_path)
    queue = WorkflowRunner(workflow, run_directory=tmp_path / "run")._initial_queue()
    assert nodes["manager"].id in queue
    assert nodes["stop"].id not in queue


def test_retry_task_response_resets_the_attempt_counter(tmp_path: Path) -> None:
    workflow, nodes = build_flow(tmp_path)
    runner = WorkflowRunner(workflow, run_directory=tmp_path / "run")
    key = f"{nodes['stop'].id}:task-1"
    runner.checkpoint.task_progress[nodes["manager"].id] = {
        "active_task_id": "task-1"
    }
    runner.checkpoint.calibration_attempts[key] = 1
    runner.intervention_responses[nodes["stop"].id] = {"action": "retry_task"}
    result = runner._execute_calibrator(
        nodes["stop"], {}, {}, tmp_path, None
    )
    assert result.data["action"] == "retry_task"
    assert runner.checkpoint.calibration_attempts.get(key, 0) == 0


def test_broken_agent_answer_still_produces_a_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def responder(payload: object) -> str:
        call = dict(payload)  # type: ignore[arg-type]
        if call.get("model") == "reviewer-model":
            return json.dumps(
                {
                    "verdict": False,
                    "score": 1,
                    "reason": "Bad",
                    "must_fix": ["Redo everything"],
                },
                ensure_ascii=False,
            )
        if call.get("model") == "calibrator-model":
            return "I thought it over and decided to reply with plain text"
        return "done"

    monkeypatch.setattr(codex_adapter, "FAKE_RESPONDER", responder)
    workflow, _nodes = build_flow(tmp_path)
    events: list[dict] = []
    WorkflowRunner(
        workflow, on_event=events.append, run_directory=tmp_path / "run"
    ).run()
    request = next(
        event["request"]
        for event in events
        if event["type"] == "intervention_required"
    )
    assert request["report"]["analysis_error"]
    assert request["report"]["points"][0]["title"] == "Redo everything"


def test_checkpoint_round_trips(tmp_path: Path) -> None:
    checkpoint = RunCheckpoint(started=True, steps=4, queue=["a", "b"])
    checkpoint.calibration_attempts["node:task"] = 1
    request = {"type": "calibration", "node_id": "node"}
    path = save_checkpoint(
        tmp_path,
        checkpoint,
        project_path=tmp_path / "flow.flowai.json",
        request=request,
    )
    restored = load_checkpoint(tmp_path)
    assert path.name == CHECKPOINT_FILE
    assert restored is not None
    state, saved_request = restored
    assert state.steps == 4
    assert state.queue == ["a", "b"]
    assert state.calibration_attempts == {"node:task": 1}
    assert saved_request == request


def test_find_pending_run_picks_the_newest(tmp_path: Path) -> None:
    project = tmp_path / "flow.flowai.json"
    project.write_text("{}", encoding="utf-8")
    older = tmp_path / "runs" / "20260101-000000-000000"
    newer = tmp_path / "runs" / "20260201-000000-000000"
    for directory in (older, newer):
        directory.mkdir(parents=True)
        save_checkpoint(
            directory,
            RunCheckpoint(started=True),
            project_path=project,
            request={"type": "calibration"},
        )
    assert find_pending_run(project) == newer


def test_find_pending_run_ignores_cleared_checkpoints(tmp_path: Path) -> None:
    project = tmp_path / "flow.flowai.json"
    project.write_text("{}", encoding="utf-8")
    directory = tmp_path / "runs" / "20260101-000000-000000"
    directory.mkdir(parents=True)
    save_checkpoint(
        directory,
        RunCheckpoint(started=True),
        project_path=project,
        request={"type": "calibration"},
    )
    clear_checkpoint(directory)
    assert find_pending_run(project) is None


def test_find_pending_run_ignores_other_projects(tmp_path: Path) -> None:
    project = tmp_path / "flow.flowai.json"
    other = tmp_path / "other.flowai.json"
    project.write_text("{}", encoding="utf-8")
    directory = tmp_path / "runs" / "20260101-000000-000000"
    directory.mkdir(parents=True)
    save_checkpoint(
        directory,
        RunCheckpoint(started=True),
        project_path=other,
        request={"type": "calibration"},
    )
    assert find_pending_run(project) is None


def test_load_checkpoint_returns_none_for_a_broken_file(tmp_path: Path) -> None:
    (tmp_path / CHECKPOINT_FILE).write_text("not json", encoding="utf-8")
    assert load_checkpoint(tmp_path) is None


def test_apply_rewrites_a_task_prompt(tmp_path: Path) -> None:
    workflow, nodes = build_flow(tmp_path)
    report = parse_report({}, **{**CONTEXT, "node_id": nodes["stop"].id})
    report.edits = [
        ProposedEdit(
            target="task_prompt",
            task_id="task-1",
            label="Clarify",
            before="Create a map",
            after="Create a map with a grid",
        )
    ]
    applied = apply_edits(report, workflow, skills_root=tmp_path / "skills")
    assert [item.ok for item in applied] == [True]
    assert nodes["manager"].config["tasks"][0]["prompt"] == (
        "Create a map with a grid"
    )


def test_apply_replaces_a_fragment_inside_node_instructions(tmp_path: Path) -> None:
    workflow, nodes = build_flow(tmp_path)
    nodes["executor"].config["instructions"] = "Do a good job.\nTake your time."
    report = parse_report({}, **{**CONTEXT, "node_id": nodes["stop"].id})
    report.edits = [
        ProposedEdit(
            target="node_instructions",
            node_id=nodes["executor"].id,
            label="Clarify",
            before="Do a good job.",
            after="Do a good job and check the grid.",
        )
    ]
    applied = apply_edits(report, workflow, skills_root=tmp_path / "skills")
    assert applied[0].ok is True
    assert nodes["executor"].config["instructions"] == (
        "Do a good job and check the grid.\nTake your time."
    )


def test_apply_rewrites_a_skill_file_and_backs_it_up(tmp_path: Path) -> None:
    skills_root = tmp_path / "skills"
    directory = skills_root / "birds-map"
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(
        "---\nname: birds-map\ndescription: Map\n---\n\n"
        "Arrange the objects nicely.\n",
        encoding="utf-8",
    )
    workflow, nodes = build_flow(tmp_path)
    report = parse_report({}, **{**CONTEXT, "node_id": nodes["stop"].id})
    report.edits = [
        ProposedEdit(
            target="skill_file",
            skill="birds-map",
            path=str(directory / "SKILL.md"),
            label="Grid rule",
            before="Arrange the objects nicely.",
            after="Place objects on grid points.",
        )
    ]
    applied = apply_edits(
        report,
        workflow,
        skills_root=skills_root,
        backups_root=tmp_path / "backups",
    )
    assert applied[0].ok is True
    assert "on grid points" in (directory / "SKILL.md").read_text(encoding="utf-8")
    backups = list((tmp_path / "backups" / "birds-map").iterdir())
    assert len(backups) == 1
    assert "nicely" in (backups[0] / "SKILL.md").read_text(encoding="utf-8")


def test_apply_reports_a_fragment_that_no_longer_matches(tmp_path: Path) -> None:
    skills_root = tmp_path / "skills"
    directory = skills_root / "birds-map"
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text("completely different text", encoding="utf-8")
    workflow, nodes = build_flow(tmp_path)
    report = parse_report({}, **{**CONTEXT, "node_id": nodes["stop"].id})
    report.edits = [
        ProposedEdit(
            target="skill_file",
            skill="birds-map",
            path=str(directory / "SKILL.md"),
            label="Rule",
            before="this fragment is missing",
            after="new",
        )
    ]
    applied = apply_edits(
        report,
        workflow,
        skills_root=skills_root,
        backups_root=tmp_path / "b",
    )
    assert applied[0].ok is False
    assert "not found" in applied[0].message


def test_apply_refuses_a_path_outside_the_skills_root(tmp_path: Path) -> None:
    workflow, nodes = build_flow(tmp_path)
    outside = tmp_path / "secret.md"
    outside.write_text("secret", encoding="utf-8")
    report = parse_report({}, **{**CONTEXT, "node_id": nodes["stop"].id})
    report.edits = [
        ProposedEdit(
            target="skill_file",
            path=str(outside),
            label="Unsafe edit",
            before="secret",
            after="broken",
        )
    ]
    applied = apply_edits(
        report,
        workflow,
        skills_root=tmp_path / "skills",
        backups_root=tmp_path / "b",
    )
    assert applied[0].ok is False
    assert outside.read_text(encoding="utf-8") == "secret"


def test_apply_refuses_a_script_file(tmp_path: Path) -> None:
    skills_root = tmp_path / "skills"
    directory = skills_root / "birds-map" / "scripts"
    directory.mkdir(parents=True)
    script = directory / "run.py"
    script.write_text("print(1)", encoding="utf-8")
    (skills_root / "birds-map" / "SKILL.md").write_text(
        "---\nname: birds-map\ndescription: Map\n---\n", encoding="utf-8"
    )
    workflow, nodes = build_flow(tmp_path)
    report = parse_report({}, **{**CONTEXT, "node_id": nodes["stop"].id})
    report.edits = [
        ProposedEdit(
            target="skill_file",
            path=str(script),
            label="Code edit",
            before="print(1)",
            after="print(2)",
        )
    ]
    applied = apply_edits(
        report,
        workflow,
        skills_root=skills_root,
        backups_root=tmp_path / "b",
    )
    assert applied[0].ok is False
    assert script.read_text(encoding="utf-8") == "print(1)"


def test_apply_skips_unchecked_edits(tmp_path: Path) -> None:
    workflow, nodes = build_flow(tmp_path)
    report = parse_report({}, **{**CONTEXT, "node_id": nodes["stop"].id})
    report.edits = [
        ProposedEdit(
            target="task_prompt",
            task_id="task-1",
            label="Do not apply",
            before="Create a map",
            after="Should not happen",
            accepted=False,
        )
    ]
    assert apply_edits(report, workflow, skills_root=tmp_path / "s") == []
    assert nodes["manager"].config["tasks"][0]["prompt"] == "Create a map"


def test_pin_skills_adds_them_to_the_executor(tmp_path: Path) -> None:
    skills_root = tmp_path / "skills"
    (skills_root / "image-cutout").mkdir(parents=True)
    (skills_root / "image-cutout" / "SKILL.md").write_text(
        "---\nname: image-cutout\ndescription: Background\n---\n", encoding="utf-8"
    )
    workflow, nodes = build_flow(tmp_path)
    pinned = pin_skills(
        workflow,
        nodes["executor"].id,
        ["image-cutout"],
        skills_root=skills_root,
    )
    assert pinned == ["image-cutout"]
    assert nodes["executor"].config["skills"][0]["name"] == "image-cutout"


def test_pin_skills_ignores_unknown_names(tmp_path: Path) -> None:
    workflow, nodes = build_flow(tmp_path)
    assert pin_skills(
        workflow,
        nodes["executor"].id,
        ["does-not-exist"],
        skills_root=tmp_path / "skills",
    ) == []
