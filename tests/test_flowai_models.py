"""Local model discovery and selection regression checks. No real service calls."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import openai_codex
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from flowai import codex_adapter, codex_auth
from flowai.calibration import CalibrationReport
from flowai.engine import WorkflowRunner
from flowai.models import AGENT_KINDS, FlowEdge, FlowNode, Workflow
from flowai.persistence import load_workflow, save_workflow
from flowai.ui.calibration_dialog import CalibrationDialog
from flowai.ui.canvas import NodeItem
from flowai.ui.flow_composer_dialog import FlowComposerDialog
from flowai.ui.inspector import Inspector
from flowai.ui.main_window import MainWindow

RECENT = (
    "gpt-6.3-astra",
    "gpt-6.2-astra",
    "gpt-6.2-sol",
    "gpt-6.1-terra",
    "gpt-6.1-sol",
    "gpt-6-astra",
    "gpt-6-sol",
    "gpt-6-luna",
)
OLD = ("gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna")


@pytest.fixture(autouse=True)
def private_catalog(tmp_path, monkeypatch):
    directory = tmp_path / "local profile Ω"
    directory.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(directory))
    monkeypatch.setenv("FLOWAI_FAKE_CODEX", "1")
    monkeypatch.setattr(
        codex_auth,
        "create_codex",
        lambda *args, **kw: pytest.fail("Unexpected SDK call"),
    )
    return directory / "models_cache.json"


@pytest.fixture
def app():
    app = QApplication.instance() or QApplication([])
    old = app.quitOnLastWindowClosed()
    app.setQuitOnLastWindowClosed(False)
    yield app
    app.processEvents()
    app.setQuitOnLastWindowClosed(old)


@pytest.fixture
def inspector(app):
    widget = Inspector()
    widget.resize(445, 850)
    yield widget
    widget.close()
    widget.deleteLater()
    app.processEvents()


def write_catalog(path, names=RECENT):
    rows = [
        {
            "visibility": "list",
            "slug": name,
            "priority": i,
            "display_name": name.upper(),
        }
        for i, name in enumerate(names)
    ]
    path.write_text(json.dumps({"models": rows}), encoding="utf8")


def values(combo):
    return [combo.itemText(i) for i in range(combo.count())]


@pytest.mark.parametrize("kind", sorted(AGENT_KINDS))
def test_all_agent_nodes_offer_new_models_without_editing_flow(inspector, kind):
    node = FlowNode.create(kind)
    previous = Workflow(nodes=[node]).to_dict()
    changed = QSignalSpy(inspector.changed)
    inspector.set_object(node)
    combo = inspector.model_combo
    assert set(RECENT + OLD) <= set(values(combo))
    assert len(values(combo)) == len(set(values(combo)))
    assert combo.currentText() == node.config["model"] == OLD[1]
    assert combo.itemText(combo.currentIndex()) == combo.currentText()
    assert changed.count() == 0 and previous == Workflow(nodes=[node]).to_dict()
    for i, name in enumerate(RECENT):
        combo.setCurrentIndex(combo.findText(name))
        assert node.config["model"] == name
        assert changed.count() == i + 1
    assert node.config["reasoning_effort"] == "medium"


@pytest.mark.parametrize("kind", ["entry", "tasks_manager", "result"])
def test_non_agent_has_no_model_field(inspector, kind):
    node = FlowNode.create(kind)
    inspector.set_object(node)
    assert not inspector.model_combo.isVisibleTo(inspector.node_page)
    assert "model" not in node.config


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"{",
        b"[]",
        b"null",
        b"\xff",
        b'{"models":{}}',
        b'{"models":[]}',
        b'{"models":[{},null,12,{"slug":false},{"slug":"bad id"}]}',
    ],
)
def test_invalid_or_missing_catalog_keeps_choices(private_catalog, content):
    private_catalog.write_bytes(content)
    assert set(RECENT + OLD) <= set(codex_auth.node_models())


def test_unknown_visible_models_duplicates_hidden_and_custom_ids(private_catalog):
    private_catalog.write_text(
        json.dumps(
            {
                "models": [
                    {"slug": "next-generation", "visibility": "list"},
                    {"slug": "gpt-reserve", "visibility": "hide"},
                    {"slug": " hidden ", "hidden": True},
                    {"slug": "codex-auto-review", "visibility": "hide"},
                    {"slug": "next-generation", "visibility": "list"},
                    {"slug": "gpt-5.6-sol", "visibility": "hide"},
                    {"slug": "other-v1", "visibility": "list"},
                    {"slug": "bad\nvalue"},
                    {"slug": "ambiguous", "visibility": "hide"},
                    {"slug": "ambiguous", "visibility": "list"},
                    {"slug": "internal", "visibility": "internal"},
                ]
            }
        ),
        encoding="utf8",
    )
    assert codex_auth.node_models() == [
        "next-generation",
        "other-v1",
        "gpt-5.6-terra",
        "gpt-5.6-luna",
    ]
    assert codex_auth.available_models() == ["next-generation", "other-v1"]


def test_default_home_when_no_override(tmp_path, monkeypatch):
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    target = tmp_path / ".codex" / "models_cache.json"
    target.parent.mkdir()
    write_catalog(target, ["model-from-home"])
    assert codex_auth.node_models()[0] == "model-from-home"


def test_cache_invalidated_on_replacement_and_not_mutable(private_catalog, monkeypatch):
    write_catalog(private_catalog, ["future-model"])
    calls = []
    original = Path.read_bytes

    def read(self):
        if self == private_catalog:
            calls.append(1)
        return original(self)

    monkeypatch.setattr(Path, "read_bytes", read)
    names = codex_auth.node_models()
    names.clear()
    assert all(codex_auth.node_models()[0] == "future-model" for _ in range(100))
    assert calls == [1]
    other = private_catalog.with_suffix(".new")
    write_catalog(other, ["changed-model", "added-model"])
    other.replace(private_catalog)
    assert codex_auth.node_models()[:2] == ["changed-model", "added-model"]
    assert calls == [1, 1]
    private_catalog.unlink()
    assert "changed-model" not in codex_auth.node_models()


def test_respects_catalog_override_without_leaking_other_profile(
    private_catalog, monkeypatch, tmp_path
):
    other = tmp_path / "other" / "models_cache.json"
    other.parent.mkdir()
    write_catalog(private_catalog, ["model-A"])
    write_catalog(other, ["model-B"])
    at = private_catalog.stat().st_mtime_ns
    os.utime(other, ns=(at, at))
    assert codex_auth.node_models()[0] == "model-A"
    monkeypatch.setenv("CODEX_HOME", str(other.parent))
    assert codex_auth.node_models()[0] == "model-B"
    assert "model-A" not in codex_auth.node_models()


def test_catalog_write_recovery(private_catalog):
    write_catalog(private_catalog, ["before"])
    assert "before" in codex_auth.node_models()
    private_catalog.write_text('{"models":[', encoding="utf-8")
    assert set(RECENT + OLD) <= set(codex_auth.node_models())
    write_catalog(private_catalog, ["after"])
    assert codex_auth.node_models()[0] == "after"


def test_oversized_catalog_is_not_loaded(private_catalog, monkeypatch):
    with private_catalog.open("wb") as stream:
        stream.truncate(8 * 1024 * 1024 + 1)
    monkeypatch.setattr(
        codex_auth, "_read_model_catalog", lambda *_: pytest.fail("Too large")
    )
    assert set(RECENT + OLD) <= set(codex_auth.node_models())


def test_composer_sdk_fallback_filters_hidden_models(private_catalog, monkeypatch):
    from contextlib import nullcontext

    private_catalog.write_text(
        '{"models":[{"slug":"internal","visibility":"hide"}]}', encoding="utf-8"
    )
    items = [
        SimpleNamespace(id="service", hidden=True),
        SimpleNamespace(id="internal"),
        SimpleNamespace(id="  live-model  "),
        SimpleNamespace(model="live-model"),
        SimpleNamespace(name="alternative"),
    ]
    client = SimpleNamespace(models=lambda: SimpleNamespace(data=items))
    monkeypatch.setattr(codex_auth, "create_codex", lambda **kw: nullcontext(client))
    assert codex_auth.available_models() == ["live-model", "alternative"]
    items.clear()
    assert codex_auth.available_models()[0] == "gpt-5.6-terra"
    assert set(RECENT) <= set(codex_auth.available_models())


def test_keyboard_menu_and_manual_identifier_survive_reopening(
    inspector, app, private_catalog
):
    write_catalog(private_catalog)
    node = FlowNode.create("calibrator")
    inspector.set_object(node)
    inspector.show()
    app.processEvents()
    combo = inspector.model_combo
    combo.showPopup()
    app.processEvents()
    QTest.keyClick(combo.view(), Qt.Key.Key_Home)
    QTest.keyClick(combo.view(), Qt.Key.Key_Down)
    QTest.keyClick(combo.view(), Qt.Key.Key_Return)
    app.processEvents()
    assert combo.currentText() == node.config["model"] == RECENT[1]
    edit = combo.lineEdit()
    edit.setFocus()
    edit.selectAll()
    QTest.keyClicks(edit, "custom-v2")
    QTest.keyClick(edit, Qt.Key.Key_Return)
    app.processEvents()
    combo.showPopup()
    app.processEvents()
    QTest.keyClick(combo.view(), Qt.Key.Key_Escape)
    app.processEvents()
    assert combo.currentText() == node.config["model"] == "custom-v2"
    assert "custom-v2" not in values(combo)


def test_model_popup_refresh_preserves_raw_text_and_no_write(
    app, inspector, private_catalog
):
    node = FlowNode.create("executor")
    node.config["model"] = "my-custom-id"
    inspector.set_object(node)
    inspector.show()
    app.processEvents()
    combo = inspector.model_combo
    changed = QSignalSpy(inspector.changed)
    write_catalog(private_catalog, ["future-live-model", "other-model"])
    combo.showPopup()
    app.processEvents()
    assert combo.view().isVisible()
    assert values(combo)[:2] == ["future-live-model", "other-model"]
    assert combo.currentText() == node.config["model"] == "my-custom-id"
    assert changed.count() == 0
    row = combo.model().index(0, 0)
    rectangle = combo.view().visualRect(row)
    QTest.mouseClick(
        combo.view().viewport(), Qt.MouseButton.LeftButton, pos=rectangle.center()
    )
    app.processEvents()
    assert node.config["model"] == "future-live-model"
    assert changed.count() == 1
    write_catalog(private_catalog, ["third-model"])
    combo.showPopup()
    app.processEvents()
    combo.hidePopup()
    assert combo.currentText() == node.config["model"] == "future-live-model"
    assert "future-live-model" not in values(combo)
    assert changed.count() == 1
    combo.setEditText("another-identifier")
    assert node.config["model"] == "another-identifier"
    inspector.set_execution_locked(True)
    combo.showPopup()
    assert not combo.view().isVisible()
    assert node.config["model"] == "another-identifier"


def test_manual_edit_then_same_index_other_node(inspector):
    first = FlowNode.create("executor")
    second = FlowNode.create("task_reviewer")
    inspector.set_object(first)
    inspector.model_combo.setEditText("private-model")
    assert first.config["model"] == "private-model"
    inspector.set_object(second)
    assert (
        inspector.model_combo.currentText() == second.config["model"] == "gpt-5.6-terra"
    )
    inspector.instructions_edit.setPlainText("test")
    assert second.config["model"] == "gpt-5.6-terra"
    inspector.set_object(first)
    assert inspector.model_combo.currentText() == "private-model"


@pytest.mark.parametrize("name", [*RECENT, *OLD, "custom/new-v1"])
def test_saved_exact_identifier_in_all_agent_nodes(inspector, tmp_path, name):
    graph = Workflow(nodes=[FlowNode.create(kind) for kind in sorted(AGENT_KINDS)])
    inspector.set_workflow(graph)
    for node in graph.nodes:
        inspector.set_object(node)
        inspector.model_combo.setCurrentText(name)
    target = save_workflow(graph, tmp_path / "test-Ω.flowai.json")
    saved = target.read_bytes()
    loaded = load_workflow(target)
    inspector.set_workflow(loaded)
    for node in loaded.nodes:
        inspector.set_object(node)
        assert node.config["model"] == inspector.model_combo.currentText() == name
        assert name in NodeItem(node)._subtitle()
    assert target.read_bytes() == saved


def test_new_and_existing_model_in_calibration(app, private_catalog):
    write_catalog(private_catalog, ["next-id", *RECENT])
    for name in ["next-id", "private-model", *OLD, *RECENT]:
        dialog = CalibrationDialog(
            CalibrationReport("stop", "Stop", "task", "Task", "Flow", 1, 2),
            models=codex_auth.node_models(),
            default_model=name,
            default_effort="high",
        )
        assert dialog.model_combo.currentText() == name
        assert values(dialog.model_combo).count(name) == 1
        dialog._decide("regenerate")
        assert dialog.model == name and dialog.effort == "high"
        dialog.deleteLater()


def test_composer_uses_local_catalog_without_service(app, private_catalog):
    write_catalog(private_catalog)
    dialog = FlowComposerDialog()
    assert values(dialog.model) == list(RECENT)
    dialog.close()
    dialog.deleteLater()


def test_main_window_selection_and_title_change_do_not_swap_models(
    app, private_catalog, tmp_path
):
    write_catalog(private_catalog)
    win = MainWindow(
        check_account_on_start=False,
        restore_workspaces=False,
        restore_layout=False,
        settings=QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat),
    )
    win.new_workflow()
    win.show()
    app.processEvents()
    try:
        node = win.scene.workflow.nodes_of_kind("executor")[0]
        win.inspector.set_object(node)
        win.inspector.model_combo.setCurrentIndex(0)
        assert node.config["model"] == RECENT[0]
        assert RECENT[0] in win.scene.node_items[node.id]._subtitle()
        win.inspector.set_object(win.scene.workflow.nodes_of_kind("task_reviewer")[0])
        win.inspector.set_object(node)
        assert win.inspector.model_combo.currentText() == RECENT[0]
        assert win.current_workspace.dirty
    finally:
        win.dirty = win.current_workspace.dirty = False
        win.close()
        win.deleteLater()


@pytest.mark.parametrize("name", RECENT)
def test_real_runner_with_fake_model_service(tmp_path, inspector, name, monkeypatch):
    source = FlowNode.create("entry")
    source.config["text"] = "Test"
    target = FlowNode.create("executor")
    inspector.set_object(target)
    inspector.model_combo.setCurrentIndex(inspector.model_combo.findText(name))
    edge = FlowEdge.create(source.id, target.id)
    edge.source_path = "text"
    edge.target_variable = "prompt"
    flow = Workflow(nodes=[source, target], edges=[edge], workspace=str(tmp_path))
    monkeypatch.setattr(codex_adapter, "FAKE_CALLS", [])
    monkeypatch.setattr(codex_adapter, "FAKE_RESPONDER", None)
    saved = save_workflow(flow, tmp_path / "run.flowai.json")
    loaded = load_workflow(saved)
    runner = WorkflowRunner(loaded)
    runner.run()
    assert runner.checkpoint.run_state == "finished"
    assert [call["model"] for call in codex_adapter.FAKE_CALLS] == [name]


@pytest.mark.parametrize("name", RECENT)
def test_installed_sdk_converts_start_and_resume_model_without_transport(
    name, monkeypatch, tmp_path
):
    # Use the real SDK's parameter conversion, with the transport replaced entirely.
    from openai_codex.client import CodexClient

    class Recorder:
        thread_start = CodexClient.thread_start
        thread_resume = CodexClient.thread_resume

        def __init__(self):
            self.seen = []

        def request(self, method, payload, **kwargs):
            if method == "thread/resume":
                assert payload["threadId"] == "synthetic"
            self.seen.append((method, json.loads(json.dumps(payload))["model"]))
            return SimpleNamespace(thread=SimpleNamespace(id="synthetic"))

        def turn_start(self, thread_id, wire_input, *, params):
            assert thread_id == params.thread_id == "synthetic"
            assert params.model in (None, name)
            return SimpleNamespace(turn=SimpleNamespace(id="local-turn"))

    client = object.__new__(openai_codex.Codex)
    recording = Recorder()
    client._client = recording
    monkeypatch.delenv("FLOWAI_FAKE_CODEX", raising=False)

    class Turn:
        status = None
        final_response = "done"
        items = ()
        usage = None

    adapter = codex_adapter.CodexAdapter()
    adapter._module = openai_codex
    adapter._client = client
    monkeypatch.setattr(adapter, "_consume_turn", lambda *_: Turn())
    for thread in ["", "synthetic"]:
        adapter.run_agent(
            prompt="Test",
            developer_instructions="",
            model=name,
            sandbox="read-only",
            workspace=tmp_path,
            resume_thread_id=thread,
        )
    assert recording.seen == [("thread/start", name), ("thread/resume", name)]
