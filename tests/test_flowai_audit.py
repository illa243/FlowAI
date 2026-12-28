"""Offline regression cases for FlowAI 0.4.0. Only tmp_path and simulated agents."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from flowai import codex_adapter as ca
from flowai import runtime_state
from flowai.engine import NodeResult, RunCheckpoint, WorkflowError, WorkflowRunner
from flowai.models import FlowEdge, FlowNode, Workflow, new_managed_task
from flowai.project_layout import local_output_path
from flowai.quality_control import QAContractError, normalize_task_review
from flowai.run_history import (
    CHECKPOINT_FILE,
    RUN_FILE,
    find_pending_run,
    load_checkpoint,
    load_runs,
    recover_checkpoint_from_run_log,
    save_checkpoint,
)
from flowai.run_stats import collect_stats
from flowai.templating import safe_eval
from flowai.ui import file_watch
from flowai.ui.main_window import MainWindow

PASS = {"verdict": True, "score": 90, "reason": "ok", "must_fix": []}
FAIL = {"verdict": False, "score": 20, "reason": "not ready", "must_fix": ["fix"]}


@pytest.fixture(autouse=True)
def stub(monkeypatch):
    monkeypatch.setenv("FLOWAI_FAKE_CODEX", "1")
    monkeypatch.setattr(ca, "FAKE_RESPONDER", lambda call: json.dumps(PASS))
    monkeypatch.setattr(ca, "FAKE_CALLS", [])


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "audit.ini"), QSettings.Format.IniFormat)
    win = MainWindow(
        check_account_on_start=False, restore_workspaces=False, settings=settings
    )
    monkeypatch.setattr(win, "_notify_user", lambda *args, **kwargs: None)
    win.new_workflow()
    s = win.current_workspace
    s.project_path = tmp_path / "sample.flowai.json"
    s.run_directory = tmp_path / "runs" / "20261219"
    s.run_directory.mkdir(parents=True)
    s.run_state = "running"
    try:
        yield win, s
    finally:
        s.dirty = win.dirty = False
        s.run_state = "idle"
        s.pending_intervention = None
        win.close()
        app.processEvents()


def edge(a, b, port="out", source="data", var="input"):
    e = FlowEdge.create(a.id, b.id, port)
    e.source_path = source
    e.target_variable = var
    return e


def writer():
    n = FlowNode.create("executor")
    n.config.update(prompt_source="template", prompt="work")
    return n


def workflow(tmp_path, *nodes, edges=()):
    return Workflow(workspace=str(tmp_path), nodes=list(nodes), edges=list(edges))


def test_output_stays_in_own_project(tmp_path):
    root = tmp_path / "flow"
    root.mkdir()
    try:
        target = local_output_path("../reports/final.txt", root)
    except ValueError:
        return
    assert target.is_relative_to(root.resolve())


@pytest.mark.parametrize(
    "last,expected", [("run_finished", "completed"), ("run_failed", "failed")]
)
def test_status_after_stop_and_resume(window, last, expected):
    win, s = window
    s.run_events = [
        {"type": k} for k in ("run_started", "run_stopped", "run_started", last)
    ]
    ck = RunCheckpoint(
        started=True, run_state="finished" if last == "run_finished" else "failed"
    )
    win._run_completed(s.id, ck)
    assert s.run_state == expected
    assert not (s.run_directory / CHECKPOINT_FILE).exists()


@pytest.mark.parametrize(
    "change",
    [
        {"checks": [{"passed": "false"}]},
        {"checks": [{"status": False}]},
        {"must_fix": "missing page"},
        {"issues": {"severity": "blocking"}},
        {"checks": [{"status": "failed"}, "ignored"]},
        {"checks": ["fail"]},
    ],
)
def test_qa_rejects_bad_positive(change):
    with pytest.raises(QAContractError):
        normalize_task_review({**PASS, **change}, strict=True)


def test_result_never_treats_text_false_as_pass(tmp_path, monkeypatch):
    monkeypatch.setattr(ca, "FAKE_RESPONDER", lambda call: json.dumps(FAIL))
    q, r = FlowNode.create("task_reviewer"), FlowNode.create("result")
    e = edge(q, r, source="data.verdict", var="verdict")
    e.transform = "{{value}}"
    r.config["save_path"] = "accepted.txt"
    f = workflow(tmp_path, q, r, edges=[e])
    ck = WorkflowRunner(f).run()
    assert ck.outputs[q.id]["data"]["verdict"] is False
    assert not (tmp_path / "accepted.txt").exists()
    assert ck.outputs[r.id]["data"].get("branch") != "true"


def test_result_rejects_ambiguous_verdict():
    with pytest.raises(WorkflowError):
        WorkflowRunner._verdict_from({"verdict": [False, False]})


def test_recover_failed_parallel_branch_with_inputs(tmp_path):
    a, b = writer(), FlowNode.create("entry")
    f = workflow(tmp_path, a, b)
    ck = RunCheckpoint(
        started=True, queue=[a.id, b.id], pending_inputs={a.id: {"work": "A"}}
    )
    events = []

    def out(*args):
        raise RuntimeError("synthetic failure")

    ca.FAKE_RESPONDER = out
    WorkflowRunner(f, checkpoint=ck, on_event=events.append).run()
    assert ck.run_state == "failed"
    log = tmp_path / RUN_FILE
    log.write_text(
        json.dumps({"events": events, "checkpoint": ck.to_dict()}), encoding="utf8"
    )
    again = recover_checkpoint_from_run_log(log)
    assert set(again.queue) == {a.id, b.id}
    assert again.pending_inputs[a.id]["work"] == "A"
    ca.FAKE_RESPONDER = lambda call: "ok"
    outck = WorkflowRunner(f, checkpoint=again).run()
    assert outck.outputs[a.id]["status"] == "success"


def test_checkpoint_event_remains_a_snapshot(tmp_path):
    n = FlowNode.create("entry")
    events = []
    WorkflowRunner(workflow(tmp_path, n), on_event=events.append).run()
    first = next(e["checkpoint"] for e in events if e["type"] == "checkpoint_updated")
    assert first["active_node_id"] == n.id
    assert not first["history"] and not first["outputs"]


def test_dispatch_does_not_mutate_sources(tmp_path):
    a, b, c = [FlowNode.create("entry") for _ in range(3)]
    a.config["json"] = {"files": ["alpha"]}
    b.config["text"] = "bravo"
    f = workflow(
        tmp_path,
        a,
        b,
        c,
        edges=[edge(a, c, source="data.files"), edge(b, c, source="text")],
    )
    ck = WorkflowRunner(f).run()
    assert ck.outputs[a.id]["data"]["files"] == ["alpha"]
    assert a.config["json"]["files"] == ["alpha"]


@pytest.mark.parametrize("data", [False, 0, "", []])
def test_result_roundtrip_preserves_empty_data(data):
    saved = NodeResult("n", "success", data=data).to_dict()
    restored = NodeResult.from_dict(saved)
    assert restored.data == data and type(restored.data) is type(data)


def test_turn_interruptions_have_a_bound(tmp_path, monkeypatch):
    n = writer()
    n.config["retries"] = 0
    runner = WorkflowRunner(workflow(tmp_path, n))
    calls = []

    def interrupted(*args):
        calls.append(1)
        if len(calls) > 6:
            return NodeResult(n.id, "success", text="loop escaped by test")
        raise ca.TurnInterrupted("unexpected interruption")

    monkeypatch.setattr(runner, "_execute_node", interrupted)
    ck = runner.run()
    assert len(calls) <= 2
    assert ck.run_state == "failed"


def test_transport_reset_clears_active_task_thread(tmp_path, monkeypatch):
    n = writer()
    n.config.update(memory="task_thread", thread_source="shared")
    runner = WorkflowRunner(workflow(tmp_path, n))
    runner.checkpoint.thread_ids = {"shared:flow": "broken", "shared:other": "keep"}
    attempts = []

    def perform(self, **kwargs):
        attempts.append(kwargs["resume_thread_id"])
        if len(attempts) == 1:
            raise ca.TurnInterrupted("test", reset_thread=True)
        return ca.AgentRun(text="ok", items=[])

    monkeypatch.setattr(ca.CodexAdapter, "run_agent", perform)
    ck = runner.run()
    assert attempts == ["broken", ""]
    assert ck.thread_ids["shared:other"] == "keep"


def test_result_limit_retry_spends_one_attempt(tmp_path, monkeypatch):
    m, q, r = [FlowNode.create(k) for k in ("tasks_manager", "task_reviewer", "result")]
    task = new_managed_task("A")
    m.config["tasks"] = [task]
    r.config.update(task_attempt_limit=3, false_limit=1)
    f = workflow(
        tmp_path,
        m,
        q,
        r,
        edges=[
            edge(m, q, "next"),
            edge(q, r, var="review"),
            edge(r, m, "true"),
            edge(r, q, "false"),
            edge(r, m, "exhausted"),
        ],
    )
    key = f"{r.id}:{task['id']}"
    ck = RunCheckpoint(
        started=True,
        queue=[r.id],
        pending_inputs={r.id: {"review": dict(FAIL)}},
        port_counts={f"{r.id}:false": 1},
        task_attempts={key: 1},
        task_progress={
            m.id: {
                "active_task_id": task["id"],
                "completed_task_ids": [],
                "failed_task_ids": [],
            }
        },
    )
    assert not f.validate()
    events = []
    WorkflowRunner(f, checkpoint=ck, on_event=events.append).run()
    assert ck.run_state == "attention"
    assert any(e.get("request", {}).get("type") == "result_limit" for e in events)
    next_runner = WorkflowRunner(
        f,
        checkpoint=ck,
        intervention_responses={r.id: {"action": "add_attempts", "count": 1}},
    )
    next_runner.on_event = lambda e: (
        next_runner.request_stop() if e["type"] == "node_finished" else None
    )
    next_runner.run()
    assert ck.outputs[r.id]["data"]["branch"] == "false"
    assert ck.task_attempts[key] == 2


def test_duplicate_node_ids_rejected(tmp_path):
    a, b = FlowNode.create("entry"), FlowNode.create("entry")
    b.id = a.id
    assert workflow(tmp_path, a, b).validate()


def test_duplicate_edge_ids_rejected(tmp_path):
    a, b, c = [FlowNode.create("entry") for _ in range(3)]
    e1, e2 = edge(a, c), edge(b, c)
    e2.id = e1.id
    assert workflow(tmp_path, a, b, c, edges=[e1, e2]).validate()


def test_guarded_conditions_skip_missing_values():
    assert not safe_eval("value != null and value.score > 80", {"value": None})
    assert safe_eval("value == null or value.score > 80", {"value": None})


def test_full_stop_on_boundary_has_consistent_state(tmp_path):
    n = FlowNode.create("entry")
    runner = WorkflowRunner(workflow(tmp_path, n))
    runner.request_stop()
    ck = runner.run()
    assert ck.queue == [n.id]
    assert ck.run_state == "stopped_resumable"


def test_cached_qa_does_not_charge_twice(tmp_path):
    q = FlowNode.create("task_reviewer")
    f = workflow(tmp_path, q)
    WorkflowRunner(f).run()
    events = []
    WorkflowRunner(f, on_event=events.append).run()
    assert any(e["type"] == "agent_cache_hit" for e in events)
    assert len(ca.FAKE_CALLS) == 1
    assert collect_stats(events).nodes[0].total_tokens == 0


@pytest.mark.parametrize("setting", ["model", "reasoning_effort", "skills"])
def test_cache_invalidated_on_configuration_change(tmp_path, setting):
    q = FlowNode.create("task_reviewer")
    f = workflow(tmp_path, q)
    (tmp_path / "SKILL.md").write_text("check new criteria", encoding="utf8")
    WorkflowRunner(f).run()
    q.config[setting] = {
        "model": "new-checker",
        "reasoning_effort": "test-effort",
        "skills": [{"name": "test", "path": str(tmp_path / "SKILL.md")}],
    }[setting]
    ca.FAKE_RESPONDER = lambda call: json.dumps(FAIL)
    ck = WorkflowRunner(f).run()
    assert len(ca.FAKE_CALLS) == 2
    assert ck.outputs[q.id]["data"]["verdict"] is False


def test_same_artifact_on_next_attempt_reuses_qa(tmp_path):
    q = FlowNode.create("task_reviewer")
    f = workflow(tmp_path, q)
    work = tmp_path / "work.txt"
    work.write_text("same bytes", encoding="utf8")
    args = {"work": str(work)}
    initial = RunCheckpoint(
        started=True, queue=[q.id], pending_inputs={q.id: dict(args)}
    )
    first = WorkflowRunner(f, checkpoint=initial).run()
    ck = RunCheckpoint(
        started=True,
        queue=[q.id],
        iterations={q.id: 1},
        pending_inputs={q.id: dict(args)},
    )
    second = WorkflowRunner(f, checkpoint=ck).run()
    assert (
        first.qa_scores["flow"][0]["evaluated_artifact_hash"]
        == second.qa_scores["flow"][0]["evaluated_artifact_hash"]
    )
    assert len(ca.FAKE_CALLS) == 1


def test_text_only_retry_must_not_replay_a_rejection(tmp_path):
    q = FlowNode.create("task_reviewer")
    f = workflow(tmp_path, q)
    ca.FAKE_RESPONDER = lambda call: json.dumps(FAIL)
    WorkflowRunner(f).run()
    ck = RunCheckpoint(started=True, queue=[q.id], iterations={q.id: 1})
    WorkflowRunner(f, checkpoint=ck).run()
    assert len(ca.FAKE_CALLS) == 2


def test_changed_artifact_same_name_requires_fresh_qa(tmp_path):
    q = FlowNode.create("task_reviewer")
    f = workflow(tmp_path, q)
    path = tmp_path / "work.txt"
    for text in ("old", "new"):
        path.write_text(text, encoding="utf8")
        ck = RunCheckpoint(
            started=True, queue=[q.id], pending_inputs={q.id: {"work": str(path)}}
        )
        WorkflowRunner(f, checkpoint=ck).run()
    assert len(ca.FAKE_CALLS) == 2


@pytest.mark.parametrize("severity", ["critical", "error", "blocker"])
def test_blocking_severities_match_in_ui_and_qa(severity):
    from flowai.ui_workflow import blocking_defect_ids, has_non_overridable_issues

    review = normalize_task_review(
        {
            **FAIL,
            "issues": [
                {
                    "description": "missing file",
                    "category": "artifact_integrity",
                    "severity": severity,
                }
            ],
        }
    )
    assert has_non_overridable_issues(review) and blocking_defect_ids(review)


def test_deletion_is_recorded_and_resets_score(tmp_path):
    n = writer()
    f = workflow(tmp_path, n)
    path = tmp_path / "work.txt"
    path.write_text("temporary", encoding="utf8")

    def delete_fixture(call):
        path.unlink()
        return "done"

    ca.FAKE_RESPONDER = delete_fixture
    ck = WorkflowRunner(f).run()
    assert ck.run_state == "finished"
    assert [e["kind"] for e in ck.file_ledgers.get(n.id, [])] == ["deleted"]


def test_truncated_png_metadata_does_not_crash(tmp_path):
    p = tmp_path / "writing.png"
    p.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
    evidence = runtime_state.file_evidence(p)
    assert "width" not in evidence


def test_bad_checkpoint_types_dont_hide_previous_run(tmp_path):
    project = tmp_path / "test.flowai.json"
    old = tmp_path / "runs" / "1"
    new = old.with_name("2")
    save_checkpoint(
        old, RunCheckpoint(started=True, queue=["n"]), project_path=project, request={}
    )
    new.mkdir()
    (new / CHECKPOINT_FILE).write_text(
        json.dumps({"project_path": str(project), "checkpoint": {"steps": "?"}}),
        encoding="utf8",
    )
    assert find_pending_run(project) == old
    assert load_checkpoint(new) is None


def test_invalid_but_parseable_history_skipped(tmp_path):
    p = tmp_path / "runs" / "1"
    p.mkdir(parents=True)
    for name in (CHECKPOINT_FILE, RUN_FILE):
        (p / name).write_text("[]", encoding="utf8")
    assert load_runs(tmp_path / "runs") == []
    assert find_pending_run(tmp_path / "test.flowai.json") is None


def test_skills_restore_on_io_error_preserves_current(tmp_path, monkeypatch):
    from flowai import skills

    old, active = tmp_path / "old", tmp_path / "active"
    for path in (old, active):
        path.mkdir()
        (path / "SKILL.md").write_text(path.name, encoding="utf8")

    def failed(*args, **kwargs):
        raise OSError("simulated copy failure")

    monkeypatch.setattr(skills.shutil, "copytree", failed)
    with pytest.raises(OSError):
        skills.restore_skill(old, skills.SkillEntry("test", "", active))
    assert (active / "SKILL.md").is_file()
    assert (active / "SKILL.md").read_text(encoding="utf8") == "active"


def test_watcher_limits_initial_directories(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(file_watch, "MAX_WATCHED_DIRECTORIES", 3)
    for i in range(7):
        (tmp_path / str(i)).mkdir()
    watcher = file_watch.RunFileWatcher()
    try:
        watcher.start([tmp_path])
        assert 1 <= len(watcher._watcher.directories()) <= 3
    finally:
        watcher.stop()
        app.processEvents()


def test_ignored_directory_not_walked(tmp_path, monkeypatch):
    env = tmp_path / "nested" / ".VeNv"
    env.mkdir(parents=True)
    (env / "module.py").write_text("pass", encoding="utf8")
    visited = []
    real = os.scandir

    def track(path):
        visited.append(Path(path))
        return real(path)

    monkeypatch.setattr(os, "scandir", track)
    assert runtime_state.snapshot_workspace(tmp_path) == {}
    assert env not in visited


def test_logs_only_store_checkpoint_once(window):
    win, s = window
    ck = RunCheckpoint(started=True, queue=["next"])
    win._handle_run_event(
        s.id, {"type": "checkpoint_updated", "checkpoint": ck.to_dict()}
    )
    path = win._save_run_log_for_session(s, "stopped")
    log = json.loads(path.read_text(encoding="utf8"))
    assert log["checkpoint"]["queue"] == ["next"]
    assert all("checkpoint" not in e for e in log["events"])
    assert load_checkpoint(s.run_directory)[0].queue == ["next"]


def test_restore_keeps_pre_restart_log(window):
    win, s = window
    s.checkpoint = RunCheckpoint(started=True, queue=[s.workflow.nodes[0].id])
    s.run_events = [{"type": "run_started"}, {"type": "run_stopped"}]
    path = win._save_run_log_for_session(s, "stopped")
    save_checkpoint(
        s.run_directory, s.checkpoint, project_path=s.project_path, request={}
    )
    s.run_events = []
    s.run_directory = s.checkpoint = None
    win._restore_pending_run(s)
    s.run_events.append({"type": "run_finished"})
    win._save_run_log_for_session(s, "success")
    events = json.loads(path.read_text(encoding="utf8"))["events"]
    assert [e["type"] for e in events] == ["run_started", "run_stopped", "run_finished"]


def test_full_access_new_on_resume_requires_confirmation(window, monkeypatch):
    from flowai.ui import main_window

    win, s = window
    n = next(node for node in win.scene.workflow.nodes if node.is_agent)
    n.config["sandbox"] = "full-access"
    s.checkpoint = RunCheckpoint(started=True, queue=[n.id])
    s.run_state = "stopped"
    prompts = []

    def deny(*args, **kwargs):
        prompts.append(args[1])
        return QMessageBox.StandardButton.No

    def no_workers(*args, **kwargs):
        pytest.fail("Runner constructed before confirmation")

    monkeypatch.setattr(QMessageBox, "warning", deny)
    monkeypatch.setattr(main_window, "RunWorker", no_workers)
    win.run_workflow(resume=True)
    assert prompts == ["Full access"]


def test_run_log_recovery_does_not_pick_foreign_project(window, monkeypatch):
    win, s = window
    directory = s.run_directory
    events = [{"type": "node_started", "node_id": "not-in-this-workflow", "inputs": {}}]
    (directory / RUN_FILE).write_text(
        json.dumps({"workflow": "other", "workspace_id": "other", "events": events}),
        encoding="utf8",
    )
    s.checkpoint = None
    monkeypatch.setattr(
        QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes
    )
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: None)
    win.recover_progress_from_last_run()
    assert s.checkpoint is None


def test_save_as_failure_preserves_current_project(window, tmp_path, monkeypatch):
    from flowai.ui import main_window

    win, s = window
    old = win.project_path = s.project_path

    def fail(*args, **kwargs):
        raise OSError("simulated write failure")

    monkeypatch.setattr(
        main_window.QFileDialog,
        "getSaveFileName",
        lambda *a, **kw: (str(tmp_path / "copy.flowai.json"), ""),
    )
    monkeypatch.setattr(main_window, "save_workflow", fail)
    monkeypatch.setattr(QMessageBox, "critical", lambda *args, **kwargs: None)
    assert win.save_workflow_as() is False
    assert win.project_path == old and s.project_path == old


def test_mcp_does_not_overwrite_dotted_project_name(tmp_path):
    from flowai.mcp.drafts import DraftStore

    store = DraftStore()
    draft = store.create("test")
    store.add_node(draft, "entry")
    previous = tmp_path / "plan.flowai.json"
    previous.write_text("older revision", encoding="utf8")
    path = Path(store.save(draft, str(tmp_path / "plan.v2")))
    assert previous.read_text(encoding="utf8") == "older revision"
    assert path == tmp_path / "plan.v2.flowai.json"


def test_qa_refreshes_after_a_change_without_tasks_manager(tmp_path):
    n, q = writer(), FlowNode.create("task_reviewer")
    runner = WorkflowRunner(workflow(tmp_path, n, q))
    runner._record_qa_score(q, PASS, task_id="", artifact_hash="v1")
    runner._mark_qa_score_pending(n, "")
    assert runner.checkpoint.qa_scores["flow"][-1]["status"] == "stale"


def test_rechecking_reverted_bytes_marks_score_current(tmp_path):
    n, q = writer(), FlowNode.create("task_reviewer")
    runner = WorkflowRunner(workflow(tmp_path, n, q))
    runner._record_qa_score(q, PASS, task_id="task", artifact_hash="v1")
    runner._mark_qa_score_pending(n, "task")
    runner._record_qa_score(q, PASS, task_id="task", artifact_hash="v1", cached=True)
    assert runner.checkpoint.qa_scores["task"][-1]["status"] == "current"


def test_runtime_packets_arent_user_files(tmp_path):
    d = tmp_path / ".flowai" / "runtime" / "qa-cache"
    d.mkdir(parents=True)
    p = d / "internal.json"
    p.write_text("{}", encoding="utf8")
    assert not file_watch.is_interesting(p)
    assert p not in file_watch.scan(tmp_path)[1]


def test_deferred_watcher_cleanup(window):
    from PySide6.QtCore import QCoreApplication, QEvent

    win, s = window
    start_count = len(win.findChildren(file_watch.RunFileWatcher))
    for _ in range(4):
        s.file_watcher = file_watch.RunFileWatcher(win)
        win._run_thread_finished(s.id)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert len(win.findChildren(file_watch.RunFileWatcher)) == start_count


def test_changed_pinned_skill_file_triggers_new_review(tmp_path):
    q = FlowNode.create("task_reviewer")
    path = tmp_path / "SKILL.md"
    q.config["skills"] = [{"path": str(path), "name": "project-checks"}]
    graph = workflow(tmp_path, q)
    for version in ("v1", "v2"):
        path.write_text(version, encoding="utf8")
        WorkflowRunner(graph).run()
    assert len(ca.FAKE_CALLS) == 2


def test_recovery_can_roundtrip_a_whole_stop_resume(window, tmp_path):
    win, s = window
    a, b = FlowNode.create("entry"), writer()
    f = workflow(tmp_path, a, b, edges=[edge(a, b, source="text", var="prompt")])
    s.workflow = f

    def dispatch(event):
        win._handle_run_event(s.id, event)
        if event["type"] == "node_finished" and event["node_id"] == a.id:
            first.request_stop()

    first = WorkflowRunner(f, project_path=s.project_path, on_event=dispatch)
    one = first.run()
    win._run_completed(s.id, one)
    assert s.run_state == "stopped"
    disk, _ = load_checkpoint(s.run_directory)
    assert disk.queue == [b.id]
    s.run_state = "running"
    second = WorkflowRunner(
        f, project_path=s.project_path, checkpoint=disk, on_event=dispatch
    )
    two = second.run()
    win._run_completed(s.id, two)
    assert two.run_state == "finished" and two.iterations == {a.id: 1, b.id: 1}
    assert s.run_state == "completed"
    assert not (s.run_directory / CHECKPOINT_FILE).exists()
    assert (
        json.loads((s.run_directory / RUN_FILE).read_text(encoding="utf8"))["status"]
        == "success"
    )


def test_rollback_skill_directory_rename(tmp_path, monkeypatch):
    from flowai import skills

    old, active = tmp_path / "old", tmp_path / "active"
    for p in (old, active):
        p.mkdir()
        (p / "SKILL.md").write_text(p.name, encoding="utf8")
    real = Path.rename

    def rename(path, dest):
        if path.name == "replacement" and dest == active:
            raise OSError("simulated install failure")
        return real(path, dest)

    monkeypatch.setattr(Path, "rename", rename)
    try:
        skills.restore_skill(old, skills.SkillEntry("test", "", active))
    except OSError:
        assert (active / "SKILL.md").read_text(encoding="utf8") == "active"
    else:
        assert (active / "SKILL.md").read_text(encoding="utf8") == "old"


def test_fresh_state_is_not_a_snapshot_of_the_future(tmp_path):
    n = writer()
    runner = WorkflowRunner(workflow(tmp_path, n))
    runner.checkpoint.pending_inputs = {n.id: {"nested": [1]}}
    runner.checkpoint.task_progress = {"m": {"completed_task_ids": []}}
    events = []
    runner.on_event = events.append
    runner._checkpoint_boundary("running")
    snap = events[0]["checkpoint"]
    runner.checkpoint.pending_inputs[n.id]["nested"].append(2)
    runner.checkpoint.task_progress["m"]["completed_task_ids"].append("t")
    assert snap["pending_inputs"][n.id]["nested"] == [1]
    assert snap["task_progress"]["m"]["completed_task_ids"] == []


def test_edge_condition_still_sees_output_map(tmp_path):
    a, b = FlowNode.create("entry"), FlowNode.create("entry")
    e = edge(a, b)
    e.condition = f'outputs["{a.id}"].status == "success"'
    ck = WorkflowRunner(workflow(tmp_path, a, b, edges=[e])).run()
    assert ck.iterations[b.id] == 1


@pytest.mark.parametrize("sample", ["review_loop", "game_ui_workflow"])
def test_sample_graph_roundtrip(sample):
    import flowai
    from flowai.persistence import load_workflow

    ex = (
        Path(flowai.__file__).resolve().parents[1]
        / "examples"
        / f"{sample}.flowai.json"
    )
    f = load_workflow(ex)
    assert not f.validate()
    assert Workflow.from_dict(f.to_dict()).to_dict() == f.to_dict()


def test_positive_with_system_error_must_be_rechecked():
    with pytest.raises(QAContractError):
        normalize_task_review(
            {**PASS, "system_error": "verification interrupted"}, strict=True
        )
