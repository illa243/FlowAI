"""Regression checks for the in-memory path, scheduling, display and file scanning."""

from __future__ import annotations

import copy
import gc
import json
import os
import re
import threading
import time
from dataclasses import fields
from hashlib import sha256
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, QThread
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from flowai import engine, quality_control, runtime_state, ui_workflow
from flowai.engine import NodeResult, RunCheckpoint, WorkflowRunner
from flowai.models import FlowEdge, FlowNode, Workflow
from flowai.run_history import (
    CHECKPOINT_FILE,
    RUN_FILE,
    create_diagnostic_snapshot,
    load_checkpoint,
    save_checkpoint,
)
from flowai.ui import file_watch, main_window
from flowai.ui.main_window import MainWindow
from flowai.ui.workspace_sidebar import WorkspaceSidebar
from flowai.workspaces import WorkspaceSession


def layout(tmp_path, size=4):
    nodes = [FlowNode.create("entry", x=340 * i) for i in range(size)]
    for i, n in enumerate(nodes):
        n.id = f"entry-{i}"
        n.config.update(text=f"line-{i}", json={"nested": [i]})
    return Workflow(workspace=str(tmp_path), nodes=nodes)


def add_edge(a, b, variable="prompt"):
    e = FlowEdge.create(a.id, b.id)
    e.source_path = "text"
    e.target_variable = variable
    return e


@pytest.fixture
def editor(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    win = MainWindow(
        check_account_on_start=False,
        restore_workspaces=False,
        settings=QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat),
    )
    win.new_workflow()
    s = win.current_workspace
    assert s is not None
    win.project_path = s.project_path = tmp_path / "demo.flowai.json"
    monkeypatch.setattr(win, "_notify_user", lambda *args, **kw: None)
    monkeypatch.setattr(
        QMessageBox, "critical", lambda *a, **kw: pytest.fail(str(a[2]))
    )
    try:
        yield win, s
    finally:
        if s.run_thread is not None and s.run_worker is not None:
            s.run_worker.request_stop()
            until = time.monotonic() + 5
            while s.run_thread is not None and time.monotonic() < until:
                QTest.qWait(15)
        s.run_thread = None
        s.run_state = "idle"
        s.dirty = win.dirty = False
        assert win.close()
        app.processEvents()


def test_snapshot_saves_every_checkpoint_field(tmp_path):
    runner = WorkflowRunner(layout(tmp_path))
    ck = runner.checkpoint
    ck.started = True
    ck.queue = ["entry-2", "entry-0"]
    ck.pending_inputs = {"entry-1": {"payload": [False, 0, {"a": []}]}}
    ck.active_inputs = {"files": [{"path": "nested/file-Ω"}]}
    ck.task_attempts = {"t": 3}
    ck.thread_inputs = {"x": {"a": "v1"}}
    ck.user_requirements = {"req": ["old"]}
    ck.file_ledgers = {"entry-2": [{"x": [1, 2]}]}
    ck.qa_scores = {"test": [{"passed": False}]}
    ck.protocol_steps = {"n": [{"type": "message", "a": [1]}]}
    ck.task_transition_receipts = {"t": {"action": {"done": True}}}
    raw = runner._event_snapshot()
    assert set(raw) == {f.name for f in fields(ck)}
    assert raw == ck.to_dict()
    assert RunCheckpoint.from_event(raw).to_dict() == raw
    assert RunCheckpoint.from_dict(json.loads(json.dumps(raw))).to_dict() == raw
    save_checkpoint(
        tmp_path / "rec", RunCheckpoint.from_event(raw), project_path=None, request={}
    )
    loaded, _ = load_checkpoint(tmp_path / "rec")
    assert loaded.to_dict() == raw


@pytest.mark.parametrize(
    "key",
    [
        "pending_inputs",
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
        "protocol_records",
        "thread_inputs",
        "user_requirements",
        "thread_ids",
        "limit_grants",
        "port_counts",
        "iterations",
        "task_attempts",
        "calibration_attempts",
        "prompt_cache_keys",
        "qa_cache_keys",
        "queue",
        "learning_event_ids",
    ],
)
def test_delayed_event_never_observes_next_mutation(tmp_path, key):
    runner = WorkflowRunner(layout(tmp_path))
    ck = runner.checkpoint
    if key in ("queue", "learning_event_ids"):
        value = ["a"]

        def edit():
            value.append("b")
    elif key in ("protocol_records", "user_requirements"):
        value = {"n": ["first"]}

        def edit():
            value["n"].append("second")
    elif key == "thread_inputs":
        value = {"n": {"name": "a"}}

        def edit():
            value["n"]["name"] = "b"
    elif key in (
        "port_counts",
        "iterations",
        "task_attempts",
        "calibration_attempts",
        "limit_grants",
        "thread_ids",
        "prompt_cache_keys",
        "qa_cache_keys",
    ):
        value = {
            "n": 1
            if key not in ("thread_ids", "prompt_cache_keys", "qa_cache_keys")
            else "t"
        }

        def edit():
            value.clear()
    elif key in ("file_ledgers", "protocol_steps", "qa_scores"):
        value = {"n": [{"values": [1, None]}]}

        def edit():
            value["n"][0]["values"].append(2)
    else:
        value = {"n": {"list": [1, {"v": False}]}}

        def edit():
            value["n"]["list"][1]["v"] = True

    setattr(ck, key, value)
    original = copy.deepcopy(value)
    events = []
    runner.on_event = events.append
    runner._checkpoint_boundary("running")
    edit()
    runner._checkpoint_boundary("attention")
    assert events[0]["checkpoint"][key] == original
    assert events[1]["checkpoint"][key] == value
    assert events[0]["checkpoint"]["run_state"] == "running"
    assert events[0]["checkpoint"]["event_cursor"] == 0


def test_published_result_records_are_detached_and_iteration_history_is_stable(
    tmp_path,
):
    f = layout(tmp_path)
    runner = WorkflowRunner(f)
    node = f.nodes[0]
    value = {"details": [{"score": 70}], "files": ["a-Ω.txt"]}
    first = NodeResult(node.id, "success", data=value)
    runner._store(node, first, iteration=1)
    raw = runner._event_snapshot()
    value["details"][0]["score"] = 99
    value["files"].append("b-Ω.txt")
    runner._store(node, first, iteration=2)
    ck = runner.checkpoint
    assert raw["history"][node.id][0]["data"] == {
        "details": [{"score": 70}],
        "files": ["a-Ω.txt"],
    }
    assert len(raw["history"][node.id]) == 1
    assert len(ck.history[node.id]) == 2
    assert ck.iterations[node.id] == 2 and raw["iterations"][node.id] == 1
    assert raw["outputs"][node.id]["data"]["details"][0]["score"] == 70
    assert ck.outputs[node.id]["data"]["details"][0]["score"] == 99


def test_event_fallback_for_legacy_json_has_original_migration_rules():
    raw = {"steps": "12", "queue": [1, 2], "active_node_id": None, "event_cursor": -1}
    actual = RunCheckpoint.from_event(raw)
    assert (
        actual.steps == 12 and actual.queue == ["1", "2"] and actual.event_cursor == 0
    )
    assert actual.to_dict() == RunCheckpoint.from_dict(raw).to_dict()


def test_snapshot_copies_shared_inputs_once_and_keeps_events_independent(tmp_path):
    runner = WorkflowRunner(layout(tmp_path))
    shared = {"data": [{"value": [1, 2]}]}
    runner.checkpoint.active_inputs = {"x": shared}
    runner.checkpoint.pending_inputs = {"node": {"p": shared}}
    runner.checkpoint.retry_contracts = {"n": {"extra": (shared,)}}
    first = runner._event_snapshot()
    frozen = first["active_inputs"]["x"]
    assert frozen is first["pending_inputs"]["node"]["p"]
    assert frozen is first["retry_contracts"]["n"]["extra"][0]
    assert frozen is not shared
    shared["data"][0]["value"].append(3)
    second = runner._event_snapshot()
    assert frozen["data"][0]["value"] == [1, 2]
    assert second["active_inputs"]["x"]["data"][0]["value"] == [1, 2, 3]
    second["active_inputs"]["x"]["data"].clear()
    assert shared["data"] and frozen["data"]


def test_stored_payload_keeps_shared_subtrees_and_detaches_from_caller(tmp_path):
    f = layout(tmp_path)
    r = WorkflowRunner(f)
    leaf = ["one", {"ok": False}]
    n = f.nodes[0]
    result = NodeResult(n.id, "success", data={"a": leaf, "b": [leaf]})
    r._store(n, result, iteration=1)
    stored = r.checkpoint.outputs[n.id]["data"]
    assert stored["a"] is stored["b"][0] and stored["a"] is not leaf
    leaf[1]["ok"] = True
    assert stored["a"][1]["ok"] is False


def test_queue_uses_topology_even_when_saved_order_is_reversed(tmp_path):
    runner = WorkflowRunner(layout(tmp_path))
    runner._topo_index = {"a": 0, "b": 1, "c": 2}
    runner.checkpoint.queue = ["old", "c", "b", "a", "last"]
    assert [runner._take_next() for _ in range(5)] == ["a", "b", "c", "old", "last"]


def test_graph_rebuilt_after_edit_and_merging_inputs_keeps_original_order(tmp_path):
    f = layout(tmp_path)
    runner = WorkflowRunner(f)
    a, b, c, d = f.nodes
    f.edges = [add_edge(a, c), add_edge(b, c), add_edge(c, d)]
    events = []
    runner.on_event = events.append
    result = runner.run()
    assert result.run_state == "finished"
    starts = [e for e in events if e["type"] == "node_started"]
    assert [e["node_id"] for e in starts] == [a.id, b.id, c.id, d.id]
    assert starts[2]["inputs"] == {"prompt": ["line-0", "line-1"]}
    assert starts[3]["inputs"] == {"prompt": "line-2"}
    assert f.validate() == []
    f.edges.append(add_edge(d, c))
    assert f.validate()
    with pytest.raises(engine.WorkflowError):
        runner.run()


def test_no_subscriber_still_keeps_prompt_and_cursor(tmp_path):
    r = WorkflowRunner(layout(tmp_path))
    r._emit("agent_prompt", prompt="offline", instructions="given", attachments=["a"])
    assert (
        r._last_prompt == "offline"
        and r._last_instructions == "given"
        and r._last_attachments == ["a"]
    )
    assert r.checkpoint.event_cursor == 1
    assert r.run().event_cursor == 32


def test_one_topological_sort_per_start_and_correct_chain_order(tmp_path, monkeypatch):
    f = layout(tmp_path)
    a, b, c, d = f.nodes
    f.edges = [add_edge(a, c), add_edge(a, b), add_edge(b, d), add_edge(c, d)]
    for i, n in enumerate(f.nodes):
        n.title = f"stage-{i}"
    chain = f.describe_chain(a.id)
    assert f.topological_order() == [a.id, c.id, b.id, d.id]
    assert chain.index(c.title) < chain.index(b.title) < chain.index(d.title)
    assert a.title not in chain and chain.count(d.title) == 1
    count = 0
    original = Workflow.topological_order

    def tracked(self):
        nonlocal count
        count += 1
        return original(self)

    monkeypatch.setattr(Workflow, "topological_order", tracked)
    assert WorkflowRunner(f).run().run_state == "finished"
    assert count == 1


def test_unsubscribed_and_subscribed_workers_finish_at_the_same_cursor(tmp_path):
    f = layout(tmp_path, 8)
    events = []
    one = WorkflowRunner(f, on_event=events.append).run()
    two = WorkflowRunner(f).run()
    assert one.event_cursor == two.event_cursor == len(events) == 59
    assert one.iterations == two.iterations
    assert [e["event_cursor"] for e in events] == list(range(1, 60))


def test_repeated_status_and_unchanged_counts_avoid_rebuilding_widgets(
    editor, monkeypatch
):
    win, s = editor
    sid = s.id
    totals = {"sidebar": 0, "actions": 0, "ports": 0}

    def count(label):
        def track(*args):
            totals[label] += 1

        return track

    monkeypatch.setattr(win, "_refresh_workspace_sidebar", count("sidebar"))
    monkeypatch.setattr(win, "_update_workspace_actions", count("actions"))
    monkeypatch.setattr(win.scene, "apply_port_counts", count("ports"))
    n = win.scene.workflow.nodes[0]
    for _ in range(8):
        win._handle_run_event(sid, {"type": "node_started", "node_id": n.id})
        win._handle_run_event(
            sid,
            {
                "type": "node_finished",
                "node_id": n.id,
                "port_counts": {"n:true": 1},
                "result": {},
            },
        )
    assert totals == {"sidebar": 0, "actions": 0, "ports": 1}
    assert s.node_statuses[n.id] == "success"
    assert re.fullmatch(r"\d{2}:\d{2}:\d{2}", s.log_entries[0]["timestamp"])
    win._handle_run_event(sid, {"type": "run_paused", "port_counts": {}})
    assert s.run_state == "paused" and totals == {
        "sidebar": 1,
        "actions": 1,
        "ports": 2,
    }
    win._handle_run_event(sid, {"type": "run_resumed"})
    assert s.run_state == "running" and totals["actions"] == 2


def test_nested_editor_history_undo_redo_and_saved_state_are_independent(editor):
    win, s = editor
    n = win.scene.workflow.nodes[0]
    n.config["json"] = {"a": [1]}
    win.scene.workflow.edges[0].control_points = [{"x": 11.0, "y": 7.0}]
    win.scene.workflow.additional_folders = ["one"]
    win._initialize_workspace_history(s, saved=True)
    before = copy.deepcopy(s.saved_history_state)
    n.config["json"]["a"].append(2)
    win.scene.workflow.edges[0].control_points[0]["x"] = 17.0
    win.scene.workflow.additional_folders.append("two")
    win._mark_dirty()
    assert win.undo_action.isEnabled()
    win._commit_current_history()
    assert s.saved_history_state == before
    assert s.undo_history[-1] == before
    win.undo()
    assert win.scene.workflow.to_dict() == before and not s.dirty
    win.redo()
    assert win.scene.workflow.nodes[0].config["json"]["a"] == [1, 2]
    assert win.scene.workflow.edges[0].control_points[0]["x"] == 17.0
    assert win.scene.workflow.additional_folders == ["one", "two"]
    assert s.saved_history_state == before and s.dirty


def test_canvas_ticks_only_active_items_and_clears_removed_objects(
    editor, tmp_path, monkeypatch
):
    win, _ = editor
    scene = win.scene
    f = layout(tmp_path, 10)
    a, b, c = f.nodes[:3]
    first, second = add_edge(a, b), add_edge(b, c)
    f.edges = [first, second]
    scene.set_workflow(f)
    scene.set_node_status(a.id, "running")
    scene.set_attention(b.id, True)
    scene.set_active_edge(first.id)
    scene.set_active_edge(second.id)
    assert not scene.edge_items[first.id].is_active
    assert scene.edge_items[second.id].is_active
    seen = []
    with monkeypatch.context() as patch:
        for key, item in {**scene.node_items, **scene.edge_items}.items():
            patch.setattr(item, "update", lambda k=key: seen.append(k))
        scene._update_running_nodes()
    assert sorted(seen) == sorted([a.id, b.id, second.id])
    scene.set_node_status(a.id, "success")
    scene._remove_edge(second.id)
    assert scene._running_timer.isActive()
    scene._remove_node(b.id)
    assert not scene._running_timer.isActive()
    scene._update_running_nodes()
    assert not scene._animated_nodes and scene._active_edge is None


def test_canvas_active_reasons_reset_and_switch(editor, tmp_path):
    win, _ = editor
    scene = win.scene
    f = layout(tmp_path)
    manager = FlowNode.create("tasks_manager")
    manager.config["tasks"] = [{"id": "t", "prompt": "do"}]
    f.nodes.append(manager)
    edge = add_edge(f.nodes[0], f.nodes[1])
    f.edges = [edge]
    scene.set_workflow(f)
    scene.set_task_states(manager.id, [{"id": "t", "status": "running"}])
    scene.set_node_status(manager.id, "running")
    scene.set_attention(manager.id, True)
    scene.set_node_status(manager.id, "success")
    scene.set_attention(manager.id, False)
    assert scene._running_timer.isActive()
    manager.config["tasks"] = []
    scene.refresh_item(manager)
    assert not scene._running_timer.isActive()
    scene.set_active_edge(edge.id)
    scene.set_node_status(f.nodes[0].id, "running")
    scene.reset_statuses()
    assert not scene._running_timer.isActive()
    assert not scene.edge_items[edge.id].is_active
    scene.set_node_status(f.nodes[0].id, "running")
    scene.set_active_edge(edge.id)
    scene.set_workflow(layout(tmp_path))
    scene._update_running_nodes()
    assert not scene._running_timer.isActive()
    assert not scene._animated_nodes and scene._active_edge is None


def test_qt_worker_writes_every_boundary_before_completion(
    editor, tmp_path, monkeypatch
):
    win, s = editor
    f = layout(tmp_path, 8)
    s.workflow = f
    win.scene.set_workflow(f)
    win._initialize_workspace_history(s, saved=True)
    assert win.save_workflow()
    observed = []
    original = main_window.save_checkpoint

    def record(directory, ck, *, project_path, request):
        saved = original(directory, ck, project_path=project_path, request=request)
        data = json.loads(saved.read_text(encoding="utf-8"))
        assert data["checkpoint"] == ck.to_dict()
        observed.append((ck.event_cursor, ck.run_state, len(ck.outputs)))
        return saved

    monkeypatch.setattr(main_window, "save_checkpoint", record)
    win.run_workflow()
    end = time.monotonic() + 8
    while s.run_thread is not None and time.monotonic() < end:
        QTest.qWait(10)
    assert s.run_state == "completed" and s.run_thread is None
    assert len(observed) == 17 and observed == sorted(observed)
    assert observed[0][2] == 0 and observed[-1][1:] == ("finished", 8)
    assert not (s.run_directory / CHECKPOINT_FILE).exists()
    final = json.loads((s.run_directory / RUN_FILE).read_text(encoding="utf-8"))
    assert final["status"] == "success" and len(final["events"]) == 59
    assert all("checkpoint" not in event for event in final["events"])


def wait_for_gui(predicate, timeout=10):
    limit = time.monotonic() + timeout
    while not predicate() and time.monotonic() < limit:
        QTest.qWait(10)
    assert predicate()


@pytest.mark.parametrize("auto_gc", [True, False])
def test_concurrent_windows_share_gui_collection_and_restore_previous_state(
    editor, tmp_path, monkeypatch, auto_gc
):
    first, s1 = editor
    second = MainWindow(
        check_account_on_start=False,
        restore_workspaces=False,
        settings=QSettings(str(tmp_path / "second.ini"), QSettings.Format.IniFormat),
    )
    second.new_workflow()
    second._notify_user = lambda *a, **kw: None
    s2 = second.current_workspace
    assert s2 is not None
    roots = (tmp_path / "one", tmp_path / "two")
    for win, s, root in zip((first, second), (s1, s2), roots, strict=True):
        root.mkdir()
        win.project_path = s.project_path = root / "flow.flowai.json"
        s.workflow = layout(root, 3)
        win.scene.set_workflow(s.workflow)
        win._initialize_workspace_history(s, saved=True)
        assert win.save_workflow()
    gate = {str(root): threading.Event() for root in roots}
    entered = set()
    original = WorkflowRunner.run
    was_enabled = gc.isenabled()
    collector = main_window._RunCollector.shared()
    assert collector._workers == 0 and not collector._timer.isActive()

    def blocked(runner):
        key = runner.workflow.workspace
        entered.add(key)
        assert not QThread.isMainThread() and gate[key].wait(8)
        return original(runner)

    monkeypatch.setattr(WorkflowRunner, "run", blocked)
    try:
        (gc.enable if auto_gc else gc.disable)()
        first.run_workflow()
        second.run_workflow()
        wait_for_gui(lambda: len(entered) == 2)
        assert collector._workers == 2 and not gc.isenabled()
        assert collector._timer.isActive() == auto_gc
        gate[str(roots[0])].set()
        wait_for_gui(lambda: s1.run_thread is None and collector._workers == 1)
        assert s1.run_state == "completed"
        assert s2.run_thread is not None and not gc.isenabled()
        assert collector._timer.isActive() == auto_gc
        gate[str(roots[1])].set()
        wait_for_gui(lambda: s2.run_thread is None and collector._workers == 0)
        assert s2.run_state == "completed"
        assert gc.isenabled() == auto_gc and not collector._timer.isActive()
    finally:
        for ready in gate.values():
            ready.set()
        wait_for_gui(lambda: s1.run_thread is s2.run_thread is None)
        (gc.enable if was_enabled else gc.disable)()
        s2.dirty = second.dirty = False
        assert second.close()


def test_collector_runs_on_gui_thread_and_recovers_from_start_failure(
    editor, monkeypatch
):
    win, _ = editor
    collector = main_window._RunCollector.shared()
    was_enabled = gc.isenabled()
    calls = []
    thread = QThread(win)

    def cannot_start():
        assert not gc.isenabled()
        with monkeypatch.context() as patch:
            patch.setattr(gc, "get_count", lambda: (800, 20, 0))
            patch.setattr(gc, "get_threshold", lambda: (700, 10, 0))
            patch.setattr(
                gc,
                "collect",
                lambda generation: calls.append((QThread.isMainThread(), generation)),
            )
            collector._collect_if_due()
        raise RuntimeError("simulated failed start")

    monkeypatch.setattr(thread, "start", cannot_start)
    try:
        gc.enable()
        with pytest.raises(RuntimeError, match="failed start"):
            collector.start_thread(thread)
        assert calls == [(True, 1)]
        assert gc.isenabled() and not collector._timer.isActive()
        assert collector._workers == 0
    finally:
        (gc.enable if was_enabled else gc.disable)()
        thread.deleteLater()


def test_repeated_qt_runs_keep_gc_on_main_thread_and_wait_for_thread_exit(
    editor, tmp_path, monkeypatch
):
    win, s = editor
    s.workflow = layout(tmp_path, 10)
    win.scene.set_workflow(s.workflow)
    win._initialize_workspace_history(s, saved=True)
    assert win.save_workflow()
    collector = main_window._RunCollector.shared()
    prior = gc.isenabled()
    calls = []
    done = []
    original = win._run_thread_finished

    def finished(session_id):
        done.append((s.run_thread.isFinished(), QThread.isMainThread()))
        original(session_id)

    def trace(phase, info):
        if phase == "start" and collector._workers:
            calls.append(threading.get_ident())

    monkeypatch.setattr(win, "_run_thread_finished", finished)
    win.settings.setValue("run/skip_start_dialog", True)
    win.show()
    gc.callbacks.append(trace)
    try:
        for _ in range(4):
            win.run_workflow()
            assert not gc.isenabled()
            wait_for_gui(lambda: s.run_thread is None and collector._workers == 0)
            assert (
                s.run_state == "completed" and not win.scene._running_timer.isActive()
            )
            assert s.file_watcher is None and s.run_worker is None
            assert gc.isenabled() == prior
        assert done == [(True, True)] * 4
        assert all(tid == threading.get_ident() for tid in calls)
    finally:
        gc.callbacks.remove(trace)


def test_existing_result_files_detects_relative_duplicates_and_ignores_bad_paths(
    editor, tmp_path
):
    win, s = editor
    sample = tmp_path / "result"
    sample.write_bytes(b"ok")
    data = {
        "path": "result",
        "alias": [
            str(sample),
            "  result  ",
            "bad\0path",
            "missing",
            "missing",
            "x" * 4096,
        ],
    }
    assert win._existing_result_files(s, {"data": data}) == [str(sample.resolve())]


def test_watcher_skips_known_names_but_finds_new_subfolders(tmp_path):
    app = QApplication.instance() or QApplication([])
    existing = tmp_path / "known.bin"
    existing.write_bytes(b"before")
    watcher = file_watch.RunFileWatcher()
    caught = []
    watcher.file_ready.connect(caught.append)
    watcher.start([tmp_path])
    try:
        existing.write_bytes(b"after")
        sub = tmp_path / "new"
        sub.mkdir()
        (sub / "ignore.tmp").write_bytes(b"skip")
        fresh = sub / "new-Ω.txt"
        fresh.write_bytes(b"ok")
        _, files = file_watch.scan(tmp_path, known_files={str(existing)})
        assert files == [fresh]
        watcher.rescan()
        watcher.rescan()
        assert caught == [str(fresh)]
    finally:
        watcher.stop()
        app.processEvents()


@pytest.mark.parametrize("hash_files", [True, False])
def test_snapshot_keeps_paths_metadata_and_filtering(tmp_path, hash_files):
    deep = tmp_path / "my project Ω" / "subfolder"
    deep.mkdir(parents=True)
    runtime = tmp_path / ".flowai" / "runtime"
    runtime.mkdir(parents=True)
    (runtime / "test").write_bytes(b"skip")
    file = deep / "a.txt"
    file.write_bytes(b"local")
    (deep / "flowai-run.json").write_bytes(b"skip")
    (deep / ".flowai-checkpoint.json.id.tmp").write_bytes(b"skip")
    table = runtime_state.snapshot_workspace(
        tmp_path, hash_all=hash_files, ignore_runtime=True
    )
    assert list(table) == ["my project Ω/subfolder/a.txt"]
    item = next(iter(table.values()))
    assert (item.size, item.mtime_ns) == (file.stat().st_size, file.stat().st_mtime_ns)
    assert item.sha256 == (runtime_state.file_sha256(file) if hash_files else "")
    assert len(runtime_state.snapshot_workspace(tmp_path, ignore_runtime=False)) == 4


@pytest.mark.parametrize("size", [0, 1, 131071, 131072, 131073, 262144, 1048593])
def test_file_digests_match_for_empty_partial_and_whole_buffers(tmp_path, size):
    p = tmp_path / "file-Ω.bin"
    content = bytes(range(256)) * (size // 256) + bytes(range(size % 256))
    p.write_bytes(content)
    expected = sha256(content).hexdigest().upper()
    assert runtime_state.file_sha256(p) == quality_control.file_sha256(p) == expected
    manifest = create_diagnostic_snapshot(
        tmp_path, project_path=p, run_directory=tmp_path / "missing"
    )
    entries = json.loads(manifest.read_text(encoding="utf-8"))["files"]
    assert len(entries) == 1
    assert entries[0]["sha256"] == expected and entries[0]["size_bytes"] == size


def test_variant_verification_streams_all_bytes_and_detects_changes(
    tmp_path, monkeypatch
):
    items = []
    for i in range(1, 5):
        p = tmp_path / f"test{i}.png"
        data = b"\x89PNG\r\n\x1a\n" + bytes([i]) * (262144 + i)
        p.write_bytes(data)
        items.append(
            {
                "path": p.name,
                "variant_id": f"V{i:02d}",
                "sha256": sha256(data).hexdigest().upper(),
            }
        )
    raw = {"round_id": "round", "variants": items}

    def forbidden(*args):
        pytest.fail("Variant verification should not load the entire image")

    monkeypatch.setattr(Path, "read_bytes", forbidden)
    result = ui_workflow.verify_variant_manifest(raw, tmp_path)
    assert [v["sha256"] for v in result["variants"]] == [v["sha256"] for v in items]
    with (tmp_path / items[1]["path"]).open("r+b") as stream:
        stream.seek(-1, os.SEEK_END)
        stream.write(b"X")
    with pytest.raises(ValueError, match="SHA-256 mismatch for V02"):
        ui_workflow.verify_variant_manifest(raw, tmp_path)


@pytest.mark.parametrize("fail", [True, False])
def test_atomic_write_keeps_previous_copy_and_cleans_temp(tmp_path, monkeypatch, fail):
    path = tmp_path / "nested" / "info.json"
    runtime_state.atomic_write_json(path, {"version": 1})
    replace = os.replace
    calls = []

    def fake(src, dst):
        calls.append((src, dst))
        if fail or len(calls) == 1:
            raise PermissionError("simulated file lock")
        replace(src, dst)

    monkeypatch.setattr(runtime_state.os, "replace", fake)
    monkeypatch.setattr(runtime_state.time, "sleep", lambda _: None)
    if fail:
        with pytest.raises(PermissionError):
            runtime_state.atomic_write_json(path, {"version": 2})
    else:
        runtime_state.atomic_write_json(path, {"version": 2}, compact=True)
    assert len(calls) == (6 if fail else 2)
    assert json.loads(path.read_text(encoding="utf-8")) == {"version": 1 if fail else 2}
    assert list(path.parent.iterdir()) == [path]


def test_sidebar_selection_search_and_status_icons_survive_reuse(tmp_path):
    app = QApplication.instance() or QApplication([])
    items = [
        WorkspaceSession(
            display_name=f"Group {i}", project_path=tmp_path / f"flow{i}.json"
        )
        for i in range(5)
    ]
    sidebar = WorkspaceSidebar()
    try:
        sidebar.set_sessions(items, items[0].id)
        before = sidebar._cards[items[0].id]
        assert before.property("selected") is True
        items[0].run_state = "running"
        sidebar.set_sessions(items, items[1].id)
        assert before.property("selected") is False
        assert before.status_icon.property("state") == "running"
        assert sidebar._cards[items[1].id].rail.property("state") == "selected"
        items[0].run_state = "paused"
        sidebar.set_sessions(items, items[1].id)
        assert before.status_icon.property("state") == "attention"
        sidebar.search.setText("FLOW3")
        assert [i for i in range(5) if not sidebar.list_widget.item(i).isHidden()] == [
            3
        ]
        sidebar.search.clear()
        assert all(not sidebar.list_widget.item(i).isHidden() for i in range(5))
    finally:
        sidebar.spinner_timer.stop()
        sidebar.close()
        app.processEvents()
